# v0.5.1 validation notes

## 2026-09-10 Cycle1 + independent meter differential

- Cycle1 started with DHW disabled and whole-heat-pump input about 550-650 W.
- Alessio's AUX OP6C WATER FLOW field changed from 0 at rest to 37 at hydraulic startup and then settled mostly at 12-14. On AHZ-044 this is consistent with Hisense nominal flow around 12.7-12.8 L/min.
- AUX byte 38 was 5 while circulating and 100 at rest. Hisense's EC WP1 input-PWM table defines <5 as maximum speed, 5-60 as the control range toward minimum speed, and 100 as standby; v0.5.1 therefore exposes this as `wp1_pwm_command_percent`.
- AUX `unknown2` became 0x10 during Cycle1, so 0x10 cannot uniquely mean the three-way valve is in DHW position. UNKNOWN1/2/3 remain unknown.
- A real ODU 28-byte F2 frame at 17:17:51 decodes with Alessio's offsets to outdoor 16 C, evaporator gas 14 C, discharge 34 C, compressor frequency 31 Hz, compressor current 2 A and EVO 12%. This resolves the v0.5.0 zero-current/frequency issue as an offset error.
- OP94 remained correlated with machine activity, but the v0.5.0 raw==Wh conversion understated independently metered whole-unit input. v0.5.1 therefore keeps only `op94_value_raw`, payload and cadence/freshness diagnostics.
- Hisense Energy Configuration documentation confirms that capacity and power consumption can be estimated internally without an external meter; OP94 may be related, but no unit/window is assigned.
- IDU full telemetry age follows an approximately 0..3595 s sawtooth, confirming ~hourly cadence rather than a freshness-counter bug. This cadence is too sparse for continuous local thermal-energy integration.

## Offline regression

`selftest.py` checks the real Cycle1 AUX and ODU frames, both documented ODU F2 layouts, canonical flow/PWM/current/frequency/EVO discovery, neutral OP94 handling, independent ODU freshness, System OP61 freshness, legacy HA tombstones, diagnostic `enabled_by_default: false`, and the opt-in thermal arithmetic path.

---

# v0.5.0 validation notes

## v0.5.0 regressions

- `python3 selftest.py` passes with the inherited control/ACK/telemetry tests.
- Added checksum-valid OP93 and OP94 recognition tests.
- Added a synthetic OP94 sample with bytes 15..16 = `00 97` (151 decimal);
  candidate energy decodes to 151 Wh and candidate 300-second average power to
  1.812 kW.
- Added startup retained-cleanup coverage for OP94 electrical/diagnostic topics.
- Added Home Assistant discovery coverage proving that candidate electrical
  power availability follows OP94 freshness, not the unrelated thermal meter.
- The unified firmware helper was exercised in check/apply/check mode on a
  synthetic supported P1P2MQTT tree and is idempotent.
- The exact unified patch itself is the clean 44-insertions/1-deletion patch
  previously checked against reference commit `2b0f077` in a clean worktree.

The OP94 engineering interpretation remains candidate. The offline regression
validates framing, field extraction and arithmetic; it is not a substitute for
external electrical-meter validation.

## Inherited v0.4.8 evidence

## v0.4.8 regressions

- Self-test verifies that a completed transaction no longer blocks the next AUX poll.
- Self-test clears representative volatile retained IDU and energy topics.
- Self-test verifies Home Assistant freshness availability for inlet telemetry.
- Zero flow with a non-zero temperature difference produces `energy/valid=OFF`,
  clears delta-T, reports zero power and does not seed integration.
- A previously valid instantaneous energy sample becomes invalid after the IDU
  source exceeds its configured freshness limit.
- The active-DHW v0.4.7 capture replays 620 raw rows, 615 valid frames and zero
  decoder exceptions (64 OP61, 17 OP63, 50 AUX and 39 ODU frames).

The existing v0.4.7 validation below remains the evidence for the firmware and
AUX protocol changes retained unchanged by v0.4.8.

Validation includes the complete supplied v0.4.3/v0.4.4 capture corpus, the
v0.4.5 diagnostic capture that triggered the false physical Hi-Mit alarm, and
synthetic tests of the new virtual AUX path.

## AUX polling and DHW temperature

The physical Hi-Mit sequence is consistently:

1. `2F000ACAA001016C000C` AUX status request;
2. `7906` controller acknowledgement;
3. `7900...6C...` AUX status response;
4. `2F06` time-critical acknowledgement from the Hi-Mit.

Across 18,387 historical polls, 17,860 complete sequences were reconstructed
(97.13%). Known serial losses account for the remaining incomplete sequences.
The median poll interval was 12.006 seconds, median status response 83.786 ms,
and median Hi-Mit ACK delay 3.538 ms. The 17,919 decoded DHW temperature samples
ranged from 35 to 56 C.

The v0.4.7 self-test verifies the exact request, AUX decoding, local firmware ACK
classification, the no-double-ACK rule and the safety gate that refuses AUX
polling unless `firmware_auto_ack_aux` is enabled.

## Home Assistant Discovery

With `publish_unobserved_telemetry: false`, telemetry and energy discovery
records are withheld (and old retained configs tombstoned) until a valid value
has actually been decoded. A newly observed AUX status publishes the discovery
record for DHW temperature immediately.

## General decoder and TX echo regression

- 251,734 raw RX rows and 251,556 valid H-series frames replayed;
- no decoder exceptions;
- installation remains Cycle1 present, Cycle2 absent, DHW present, Pool absent;
- all 149 TX echoes from the original regression capture matched;
- two echoes exceeded three seconds, maximum 5,816.5 ms;
- no unmatched System remote frame remained in that regression capture.

The firmware installer is tested for insertion, v0.4.6-block replacement and
idempotence, and checked for both `0x49 -> 0x29` and `0x79 -> 0x2F` rules. The
result still has to be compiled in the exact P1P2MQTT source tree before live
AUX polling is enabled.

The supplied `~/P1P2_reference_snapshot` source snapshot was also inspected.
It is based on commit `2b0f0777ef018151f27bda834e6c0e8216bf73c9` and retains
the earlier installation-specific changes: 81-byte H-NET receive buffer,
H_SERIES read-back workaround, TXDBG diagnostics, enabled HNET_MONITORACK and
the early `0x49 -> 0x29` ACK before serial reporting. The dedicated
`P1P2MQTT_HNET_MONITORACK_v046_to_v047.patch` was generated against that exact
early-ACK block and passes `git apply --check` on the supplied snapshot.
