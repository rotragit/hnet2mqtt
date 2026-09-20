# Energy and COP model

## 1. Why the project has two electrical-energy views

Hisense can estimate electrical consumption internally, but the reference installation also has an independent whole-unit electricity meter. These do not measure exactly the same conceptual boundary.

The decoder therefore exposes:

1. **native/OP94 candidate energy** — what the Hisense exchange appears to report;
2. **corrected whole-unit candidate energy** — OP94 plus measured/modelled residual loads not adequately represented by OP94 on the reference machine.

Both are retained so the correction remains auditable.

## 2. OP93 / OP94 electrical candidate

The native exchange recurs about every five minutes:

```text
IDU OP93 request
ODU OP94 response ~70 ms later
```

Raw field:

```text
op94_value_raw = (frame[15] << 8) | frame[16]
```

Evidence from start/stop transients and correlation shows that the value follows the **preceding OP93 request interval**, not an instantaneous point at the OP94 reply.

Engineering candidate:

```text
electrical_energy_interval_candidate_wh = op94_value_raw
electrical_power_avg_candidate_w = raw * 3600 / paired_OP93_interval_seconds
```

The roughly 1 Wh/raw scale is strongly supported by independent metering but remains a candidate because no published field definition has formally established the unit.

### Pairing rule

A missing OP94 response must not cause the next value to be interpreted as a double-length bucket. The decoder uses paired OP93-to-OP93 timing only.

## 3. Native thermal-output candidate `0x0A`

The IDU sparse event stream contains parameter `0x0A`. It changes coherently with thermal production and falls to zero at the end of a production phase while circulation can continue for roughly two minutes.

Reference conversion:

```text
thermal_power_0a_candidate_kw = raw_0A * 0.05
```

Integration is piecewise-constant between events, with a maximum gap guard so a daemon/bus outage is not bridged silently.

On the 2026-09-19 partial capture through approximately 19:39, the integration was 17.148 kWh and the panel then showed 17.0 kWh. A later full-day reconstruction gives 23.405 kWh from `0x0A * 0.05`, while the panel later showed 24.9 kWh for the same date label. Because the panel history labels have themselves changed across observations (including previously future-dated non-zero entries), panel daily history is no longer treated as a trustworthy calendar-aligned reference until a clean clock-stable day is observed.

The scale therefore remains a **candidate**. The full-day capture also shows about 14.4 minutes of post-run circulation after `0x0A` returns to zero; residual delivered heat in that interval is now an explicit open hypothesis.

## 4. Why the old local hydraulic estimator is secondary

The physical formula remains valid:

```text
P[kW] = 4.186 * flow(L/min) * deltaT(K) / 60
```

but the project currently lacks a fully validated high-resolution conversion for the AUX flow raw field, and the old full IDU Tin/Tout path was too sparse. The legacy hydraulic integrator therefore remains optional/diagnostic rather than the primary COP path.

The sparse `08/09` event temperatures improve this situation, but the native `0x0A` quantity is currently a more promising route because it independently matches the wired controller's own daily Output total.

## 5. Residual whole-unit electrical model

External-meter observations on the AHZ-044HCDS1 reference machine showed approximately:

```text
true standby                                8 W
circulation active, compressor stopped      99 W whole-unit
```

The second number is deliberately treated as a **whole-unit state power**, not simply “the pump consumes 99 W”. It includes the machine's base electronics plus whatever remains energized during circulation.

The reference circulator nominal maximum is around 87 W, which is consistent with the measured whole-unit 99 W state once base electronics are included.

The remaining daily difference between OP94 and the external meter is compatible in magnitude with the outdoor fan, which is modulating and therefore cannot be represented perfectly by a constant nominal value.

Until fan step/RPM is decoded, v0.5.5 uses a configurable fallback:

```text
fan_fallback_w = 82 W when compressor_frequency_hz > 0  # legacy name; treat as ODU-active residual
```

This is a **calibration candidate**, not a protocol fact.

## 6. Corrected electrical-energy calculation

At each integration step:

```text
base residual power =
    circulation_w   if water_flow_raw > 0
    standby_w       otherwise

ODU-active residual power =
    fan_fallback_w  if compressor_frequency_hz > 0
    0               otherwise
```

Daily corrected electrical energy:

```text
E_corrected = E_OP94 + E_circulation + E_standby + E_fan
```

Current AHZ-044 profile:

```text
thermal_0a_kw_per_raw = 0.05
standby_w             = 8
circulation_w         = 99
fan_fallback_w        = 82
```

All four can be overridden in YAML.

## 7. Reference-day reconstruction

For the 2026-09-19 **complete raw day**, the reconstructed values are approximately:

| Contribution | Energy |
|---|---:|
| OP94 | 6.439 kWh |
| circulation residual | 0.452 kWh |
| standby residual | 0.155 kWh |
| fan fallback | 0.355 kWh |
| **corrected electrical** | **7.402 kWh** |
| `0x0A * 0.05` thermal candidate | **23.405 kWh** |

Earlier, through 19:39, the same raw stream integrated to 17.148 kWh. This proves the integrator is internally consistent. It does **not** validate the thermal scale because the panel's date-labelled history has changed across observations.

A new finding is that flow remains non-zero for a total of about 14.4 minutes after `0x0A` returns to zero. An exploratory hydraulic calculation over only those post-run tails gives about 1.383 kWh and would bring `23.405 + 1.383 = 24.788 kWh`, close to the later panel value of 24.9 kWh. Because the flow conversion is still a candidate and the panel history is unstable, this is recorded as a hypothesis rather than folded into the decoder. See `Validation/VALIDATION_V055_FULL_DAY_20260919.md`.

The electrical model is now supported by an independent next-day external-meter check on the reference unit. The 82 W term should no longer be interpreted as proven fan-motor power: it is an empirical ODU-active residual that may include fan, inverter electronics and other auxiliaries. Dynamic fan/RPM decoding is therefore optional rather than a prerequisite for the energy model.

## 8. COP publications

Two COPs are intentionally exposed:

```text
cop_op94_candidate = E_thermal_0A / E_OP94
cop_corrected_candidate = E_thermal_0A / E_corrected
```

The first is useful for comparison with the Hisense internal estimate. The second is intended to approach whole-unit COP.

Do not mix an instantaneous thermal power with the five-minute average OP94 electrical power and call the quotient an instantaneous COP. COP must compare energy over the same time window or use genuinely synchronized powers.

## 9. Configuration

Example:

```yaml
unit:
  topology: monobloc
  model: AHZ-044HCDS1

energy:
  candidate_cop:
    enabled: true
    thermal_0a_kw_per_raw: auto
    standby_w: auto
    circulation_w: auto
    fan_fallback_w: auto
    max_integration_gap_seconds: 120
```

Explicit numeric values override the built-in profile.

## 10. Important unresolved question: what exactly does OP94 include?

Hisense documentation indicates that, with energy estimation enabled and no external meter, electrical consumption can be estimated from ODU inverter feedback plus heater outputs. This is consistent with OP94 not matching the complete building-side meter perfectly.

However, the project has **not formally proved** which individual auxiliaries are included or excluded from OP94. Therefore the residual correction is empirical and installation-aware rather than presented as a universal decomposition of OP94.
