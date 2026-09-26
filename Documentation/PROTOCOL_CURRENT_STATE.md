# Current protocol state — v0.5.7

## v0.5.7 corrections

- IDU 0x06 = DHW temperature (CONFIRMED).
- IDU 0x08 = PHEX outlet temperature (CONFIRMED); the former generic sparse water-outlet name is withdrawn.
- IDU 0x03 = active/operational water target (STRONG).
- AUX OP6C f[40] and IDU OP9F f[20] = same coarse WATER FLOW value (CONFIRMED semantic); raw*0.1 m3/h is approximate/quantized.
- IDU 0x0A remains raw; universal 0.05 kW/raw instantaneous-power semantics are WITHDRAWN.
- ODU F2 f[15]/f[23] IDU-liquid candidate is WITHDRAWN; sparse ODU 0x0F is raw only.
- OP64 frame[16] = 0.1 kWh quantized thermal Output interval (CONFIRMED). Daily sums are explicitly reconstructed from intervals and may differ by a few tenths from the controller's finer internal accumulator.

This is the compact current-state reference. Historical corrections and rationale are in `PROJECT_HISTORY.md`.

## 1. Frame model and addressing

**CONFIRMED working model:**

```text
SOURCE | CONTROL | LENGTH | PAYLOAD | CHECKSUM
```

No separate destination-address byte has been demonstrated. Source/peer roles are inferred from opcode signatures and request/reply/ACK sequences.

### Observed roles on the reference installation

| Source/role | Meaning | Status |
|---|---|---|
| `0x29` | Hi-Mit System remote role | CONFIRMED |
| `0x49` | System Controller | CONFIRMED |
| `0x2F` | Hi-Mit AUX remote role | CONFIRMED |
| `0x79` | AUX Controller | CONFIRMED |
| `0x19` | IDU role | CONFIRMED |
| `0x23` | ODU role | CONFIRMED |
| `0x3F` | ODU-controller request role | CONFIRMED on reference installation |
| `0xF3` | observed ODU-controller reply source | CONFIRMED on reference installation |

Numeric roles are installation evidence, not assumed universal addresses for every topology.

## 2. System Controller operations

| Operation | Meaning | Status |
|---|---|---|
| `OP60` | installation/configuration profile | CONFIRMED category; some bits still candidate |
| `OP61` | full System status | CONFIRMED |
| `OP63` | incremental `(parameter_id,value)` System update | CONFIRMED |
| `OP65` | controller limits/profile | CONFIRMED category; only selected fields promoted |
| `OP6B` from Hi-Mit System role | Remote Command | CONFIRMED |

### Important System parameters

| ID | Meaning | Values / notes | Status |
|---:|---|---|---|
| 0 | WRITE_LOCK1 | `0x1F` locked, `0x00` unlocked | CONFIRMED |
| 8 | target-reached behavior | exposed as `dhw_target_reached_candidate` | CANDIDATE |
| 9 | WRITE_LOCK2 | `0xFF` locked, `0x00` unlocked | CONFIRMED |
| 20 | DHW status | `0x80` on, `0x00` off | CONFIRMED |
| 21 | pump status | `0x80` running, `0x00` stopped | CONFIRMED |
| 22 bit `0x08` | Auto Heat | ON observed as `0x88`, OFF `0x80` | CONFIRMED on reference installation |
| 23..37 | raw System state | retained without invented semantics | OPEN |

OP63 may carry IDs beyond 37. Those are retained raw as event evidence.

## 3. CYCLE MODE and installation state

- low bit 0 — Cycle1 Water ECO: read-only mapping used by v0.5.3+.
- low bit 1 — Cycle2 Water ECO: read-only mapping used by v0.5.3+.
- bit/value 16 remains a pump/configuration candidate and **must not** be interpreted as “DHW heating”.
- Remote Command CYCLE ENABLE Pool bit is `0x08`.

Installation topology, enabled state and active service are intentionally distinct concepts.

## 4. Favourite OP90

Controlled frames:

```text
Quiet ON   19000F010101009000000700000099
Quiet OFF  19000F01010100900000000000009E
Night ON   19000F0101010090004B00000000D5
Night OFF  19000F01010100900000000000009E
```

Mappings:

- `frame[10] = 0x07` → Quiet ON.
- `frame[9] = 0x4B` → Night ON.
- all-zero feature payload → OFF in the controlled tests.

OP90 is event-driven and not synthetically written by v0.5.5.

No dedicated immediate H-NET frame was observed for Holiday, panel Locking, or DHW Boost during the labelled tests. Panel Locking is local controller/child lock, not the Hi-Mit write-lock mechanism.

## 5. IDU sparse parameter/value events

Variable-length IDU event payloads are decoded as one-byte `(parameter_id,value)` pairs.

| ID | Meaning | Status |
|---:|---|---|
| `0x05` | IDU gas temperature | CONFIRMED |
| `0x07` | IDU liquid temperature | CONFIRMED |
| `0x08` | water outlet temperature | CONFIRMED |
| `0x09` | water inlet temperature | CONFIRMED |
| `0x0A` | native thermal-output quantity | STRONG CANDIDATE; current scale 0.05 kW/raw |
| others | retained as `event_param_XX_raw` | OPEN |

## 6. ODU sparse events

| ID | Meaning | Status |
|---:|---|---|
| `0x0F` | event-stream IDU-liquid-temperature counterpart | CANDIDATE |
| `0x11` | compressor frequency | CONFIRMED/high confidence by direct F2 correlation |
| others | retained raw | OPEN; key search area for fan step/RPM |

## 7. ODU F2

Correct 28-byte positions:

```text
f[9]   outdoor temperature
f[11]  evaporator gas temperature
f[13]  discharge temperature
f[15]  IDU liquid temperature candidate
f[17]  compressor frequency
f[18]  compressor current
f[19]  EVO %
```

For the 36-byte form the corresponding positions are `f[17], f[19], f[21], f[23], f[25], f[26], f[27]`.

No F2 field is currently presented as verified electrical power/energy.

A field taking values `80..150` was considered as possible fan step but does not go to zero when the unit is truly idle. Fan-step/RPM mapping therefore remains OPEN.

## 8. AUX OP6C

The physical Hi-Mit AUX request is:

```text
2F 00 0A CA A0 01 01 6C 00 0C
```

The sequence is:

```text
2F ... 6C 00 request
79 06
79 ... 6C 3E ... status
2F 06
```

Known fields on reference frames:

- byte 35 — DHW temperature: CONFIRMED.
- byte 38 — EC WP1 input PWM command: CONFIRMED field meaning from public mapping/documentation.
- byte 40 — WATER FLOW-related raw field: CONFIRMED relation; physical scaling unresolved.

WP1 command semantics from Hisense EC WP1 documentation:

- below/around 5% → high/max-speed end;
- 5–60% → commanded speed decreases from max to min;
- 100% → standby.

Thus `5` is not “5% pump speed”.

For flow, synchronized controller readings disproved direct L/min. v0.5.5 publishes:

```text
water_flow_raw
water_flow_m3h_approx = raw * 0.1
```

The second remains a candidate.

## 9. OP93 / OP94

Native cadence on the reference installation: about 299.7 seconds.

```text
19 ... OP93 ...
23 06
23 ... OP94 ...
19 06
```

Raw electrical candidate field:

```text
op94_value_raw = (frame[15] << 8) | frame[16]
```

Evidence shows it represents the preceding OP93 request window rather than an instantaneous sample. Independent metering strongly supports approximately `1 raw ~= 1 Wh`, but the unit remains formally unproven; candidate naming is retained.

The four timestamp bytes shared by OP93/OP94 decode as:

```text
year   = 2000 + (b0 & 0x7F)
month  = ((b0 >> 7) << 3) | (b1 & 0x07)
day    = (b1 >> 3) & 0x1F
hour   = b2 & 0x1F
minute = b3 & 0x3F
```

No timezone is attached.


## 10. OP64 native Energy Data Output

System Controller frames with operation `0x64` are emitted at approximately 30-minute cadence on the reference installation:

```text
49 00 22 01 01 01 00 64 <4-byte controller datetime> ... <frame[16]> ... CRC
```

Confirmed by the controlled 2026-09-21 DHW run:

```text
output_bucket_kwh = frame[16] * 0.1
```

The four timestamp bytes at `frame[8:12]` use the same packed controller-local clock as OP93/OP94. Retransmissions can repeat the same OP64 frame and must be deduplicated before daily summation.

On 2026-09-21, the OP64 buckets before the controlled DHW run sum to **14.4 kWh**. The run then produced buckets `27` and `33`, i.e. **2.7 + 3.3 = 6.0 kWh**, giving **20.4 kWh**, exactly matching the wired-controller `Energy Data -> Output(Day)` display.

Status: **CONFIRMED on the reference installation**, including the 0.1 kWh/raw scale and daily aggregation semantics. Cross-model validation remains desirable before claiming universality.

## 11. Explicitly withdrawn interpretations

These must not reappear without new evidence:

- `cycle_mode_raw=16` == DHW heating — disproved by operation after DHW production stopped.
- System parameter 22 bit `0x08` == DHW Boost — controlled test proves Auto Heat instead.
- AUX water-flow raw == literal L/min — disproved by synchronized wired-controller flow.
- ACK == successful state change — false; ACK only confirms transport/reception.
- RX copy of a locally transmitted frame == independent controller evidence — false because P1P2MQTT echoes local TX.
