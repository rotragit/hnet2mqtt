# Protocol notes - v0.5.7

## v0.5.7 cross-installation corrections

CONFIRMED: IDU parameter `0x06` is DHW tank temperature; `0x08` is PHEX outlet temperature; `0x09` remains water inlet; `0x05` gas and `0x07` liquid remain confirmed. IDU `0x03` is the active/operational water target sent toward the ODU, not necessarily the stored user setpoint.

CONFIRMED: AUX OP6C byte 40 and IDU OP9F byte 20 carry the same coarse water-flow quantity. `raw * 0.1 m3/h` is useful as an approximate/quantized engineering value but does not reproduce the controller's higher-resolution display.

WITHDRAWN: `IDU 0x0A * 0.05 kW/raw` is not a reliable instantaneous thermal-power mapping. The historical 2026-09-19 day-integral correlation remains documented as evidence, but v0.5.7 retains `0x0A` only as an output/capacity-related raw field. OP64 is the canonical native thermal-energy source.

WITHDRAWN: ODU F2 `f[15]` (28-byte form) / `f[23]` (36-byte form) is not promoted as IDU liquid temperature; synchronized split/monobloc observations contradict that label. Sparse ODU parameter `0x0F` is therefore retained raw only.

OP64 remains CONFIRMED at `frame[16] * 0.1 kWh` per approximately 30-minute bucket. The sum of quantized buckets is explicitly a reconstructed daily value; on 2026-09-23 it summed to 42.0 kWh while the controller reported 41.7 kWh, consistent with finer internal accumulation followed by per-bucket quantization.

## Native OP64 Energy Data Output (2026-09-21)

Controlled DHW testing resolves System Controller OP64 as the native `Energy Data -> Output` bucket stream on the reference installation. Frames are 34 bytes, carry the same packed controller-local date/time at `frame[8:12]`, and use `frame[16]` as a one-byte energy bucket with scale `0.1 kWh/raw`. Records recur at about 30-minute cadence and can be retransmitted identically.

The 2026-09-21 controller-day buckets before the test sum to 14.4 kWh. The isolated DHW run adds raw 27 and 33 (2.7 + 3.3 kWh), giving 20.4 kWh exactly matching the wired-controller Output(Day). v0.5.6 persists/deduplicates OP64 buckets and uses their daily total as the preferred native thermal-energy numerator for COP.

## Sparse IDU/ODU events and candidate energy model (2026-09-19)

The IDU emits variable-length event frames whose payload after the standard header is a sequence of one-byte `(parameter_id,value)` pairs. Controlled screenshots and synchronized captures establish on the reference installation:

- IDU `0x05` = gas temperature.
- IDU `0x07` = liquid temperature.
- IDU `0x08` = water outlet temperature.
- IDU `0x09` = water inlet temperature.
- IDU `0x0A` is a strong native thermal-output candidate. Integrating it as `raw * 0.05 kW`, held piecewise-constant until the next event, produced about 16.78 kWh through the uploaded 2026-09-19 snapshot versus 17.0 kWh shown by the wired controller for Output Total(Day). The scale remains explicitly candidate pending multi-day validation.

Short ODU parameter events observed in the long capture include `0x11`, which tracks F2 compressor frequency at much higher cadence, and `0x0F`, which tracks the F2 IDU-liquid-temperature candidate. Unknown event IDs are retained raw.

AUX OP6C `f[40]` remains a WATER FLOW-related field but the old direct-L/min engineering interpretation is disproved. The wired controller displayed approximately 1.391..1.410 m3/h while `f[40]=14`; `f[40]` falls to zero with the real circulation stop. v0.5.5 therefore publishes `water_flow_raw` and only an explicitly-candidate `raw * 0.1 m3/h` conversion. Immediate neighboring bytes do not form a simple 16-bit high-resolution flow word in the tested sequence.

The reference AHZ-044HCDS1 whole-unit meter showed about 8 W true standby and about 99 W while circulation continued with the compressor stopped. The remaining daily difference between OP94 and the external meter is of the same order as the modulating outdoor-fan load. v0.5.5 therefore provides a configurable monobloc residual-load estimator. It does not claim that OP94 formally excludes each auxiliary load; all corrected electrical/COP outputs remain candidate estimates.



## 2026-09-18 consolidation: controller clock, Favourite modes and command origin

### OP93/OP94 packed controller date/time

Across the native 2026-09-12..18 OP93 corpus, bytes `frame[8:12]` progress as a
packed date/time and are repeated verbatim at OP94 `frame[8:12]`. Differential
progression across minutes and midnight establishes:

    year   = 2000 + (b0 & 0x7F)
    month  = ((b0 >> 7) << 3) | (b1 & 0x07)
    day    = (b1 >> 3) & 0x1F
    hour   = b2 & 0x1F
    minute = b3 & 0x3F

Example captured at host wall time 2026-09-18 18:32 CEST:

    OP93: 19 00 0D 01 01 01 00 93 9A 91 31 60 C5

`9A 91 31 60` decodes to controller-local `2026-09-18T17:32`. This one-hour
summer difference is why no timezone is assigned by the decoder. High bits not
needed for year/month/day/hour/minute remain raw and uninterpreted.

The matching ODU reply begins:

    23 00 2B 01 00 01 FF 94 9A 91 31 60 ...

v0.5.4 therefore binds the OP94 interval-energy candidate to the repeated
controller timestamp and also publishes whether a paired OP93/OP94 timestamp
matches exactly.

### Favourite OP90: Quiet and Night

Two labelled ON/OFF cycles for Quiet and one labelled ON/OFF cycle for Night
identify a 15-byte IDU-role OP90 feature frame:

    Quiet ON : 19000F010101009000000700000099
    Quiet OFF: 19000F01010100900000000000009E
    Night ON : 19000F0101010090004B00000000D5
    Night OFF: 19000F01010100900000000000009E

The controlled differential is `frame[10]=0x07` for Quiet and
`frame[9]=0x4B` for Night. Each frame is followed by `23 06`. The all-zero OP90
payload was observed when each tested feature was OFF, so the decoder treats OP90
as a full Quiet/Night state observation. Because OP90 is event-driven rather
than periodic, no retained pre-restart value is trusted until a new OP90 arrives.
No synthetic OP90 write is implemented.

### Auto Heat, and withdrawal of the DHW-Boost candidate

The labelled Auto Heat test produced:

    ON : 49000C01010100633E1688CE
    OFF: 49000C01010100633E1680C6

This is System parameter ID 22 (`0x16`), `0x80 -> 0x88 -> 0x80`; bit `0x08`
therefore tracks Auto Heat on the reference installation. A correlated AUX OP6C
status changed a separate byte `0x04 -> 0x06 -> 0x04`, which is useful secondary
evidence but is not assigned an independent semantic field yet.

An earlier same-day *experimental local patch* had temporarily called parameter
22 bit `0x08` `dhw_boost_candidate`. The labelled test proves that interpretation
was wrong. v0.5.4 removes that candidate write and exposes the bit read-only as
`auto_heat_enabled`.

DHW Boost itself, Holiday and the Favourite `Locking` item produced no dedicated
immediate H-NET frame during their labelled ON/OFF tests. `Locking` is confirmed
as the controller-panel/child lock, unrelated to the Hi-Mit remote lock flags.
Holiday is likely local scheduling logic. DHW Boost remains open: it may alter
ordinary DHW behavior only when a production cycle is active, so no opcode or bit
is assigned until that active-DHW test is captured.

### Local TX origin and state confirmation invariant

A raw frame observed on the MQTT RX topic is not automatically independent bus
evidence: P1P2MQTT echoes locally written frames. v0.5.4 keeps two layers:

1. a short, consuming echo list for latency measurement;
2. a longer, non-consuming exact-wire self-origin ledger.

If an exact recent local TX reappears after the first echo was consumed, it is
still suppressed as self-origin. This prevents a local Remote Command from being
mistaken for physical Hi-Mit traffic or for a newly observed command shadow.

For control transactions, an ACK confirms transport only. Requested semantic
state changes are confirmed solely by subsequent authoritative System Controller
OP61/OP63 observations. If the target is not observed before timeout, unlock is
constructed from the freshest observed state and the transaction ends without
claiming that the requested change occurred.


## OP61/OP63 extended System parameter capture (2026-09-18)

A full OP61 System Controller status frame is 48 bytes. With the established
layout (`frame[8] == 0x3E`), bytes `frame[9]..frame[46]` provide 38 parameter
slots, IDs 0..37. Releases through v0.5.2 decoded only IDs 0..22 and discarded
the final 15 bytes. v0.5.3 retains IDs 23..37 as raw values.

OP63 carries `(parameter_id, value)` pairs and is not restricted to the IDs
currently named by the decoder. Unknown IDs are therefore retained as
`param_<id>_raw` evidence. IDs above 37 are event-only/non-retained on their
individual MQTT topics because OP61 cannot refresh them after a daemon restart;
they remain in the NDJSON capture and the current state JSON while observed.

Hi-Therma APK 1.3.8 analysis maps `controlDid16` to Cycle 1 Water ECO and
`controlDid17` to Cycle 2 Water ECO. This aligns with the public H-NET CYCLE MODE
bit description: bit 0 = C1 ECO, bit 1 = C2 ECO. v0.5.3 exposes these as
read-only derived states. The same APK identifies room ECO controls
`controlDid20..27`, but the reference installation has no configured rooms, so
`room_eco_mode_raw` bit ordering remains unsupported for semantic per-room
decode until controlled evidence is available.

The Remote Command representation for the newly observed state is not yet
proven. v0.5.3 therefore blocks normal state-changing writes if a non-zero raw
System parameter ID >=23 or non-zero room ECO byte is observed. This is a
conservative preservation rule, not a claim that OP61 parameter positions map
one-to-one onto Remote Command bytes.

## IDU cadence and retained-value finding (2026-09-04)

With the physical Hi-Mit disconnected, full IDU telemetry was observed only at
about one-hour intervals. A fresh DHW sample at 15:48:43 CEST reported inlet
53 C, outlet 57 C and flow raw 16 while the target was 55 C. This confirms the
candidate inlet/outlet byte assignment on the current installation. Earlier
26/28 C values and delta-T 2 C were old retained values from the previous hourly
sample, not live DHW measurements.

Hourly samples are too sparse for the configured 90-second integration gap, so
they may provide an instantaneous candidate power but must not bridge an hour of
energy. v0.4.8 clears volatile retained measurements at startup and publishes
source freshness separately. Zero flow invalidates delta-T and energy validity.

The 2026-09-04 v0.4.7 capture also showed AUX polling stop immediately after the
first Home Assistant write even though the transaction had succeeded. The cause
was a guard that tested whether the diagnostic transaction object existed rather
than whether its result was still `running`; v0.4.8 corrects that guard.

## Frame addressing and virtual-device scope

The working H-NET frame model is `SOURCE | CONTROL | LENGTH | PAYLOAD | CHECKSUM`.
No separate destination-address byte has been demonstrated in the captures or in
the public H-Link reverse engineering used by this project. Request/response peer
roles are therefore inferred from signatures, immediate ACKs and sequence
correlation; numeric pairs must not be described as an on-wire source/destination
header.

The recurring `0xF0` exchange on the reference bus is observed as:

    19 ... F0 ...
    23 06
    23 ... data ...
    19 06

This supports an IDU-role request / ODU-role response interpretation for the
current topology. hnet2mqtt does not originate this traffic and deliberately does
not impersonate the physical IDU or ODU. Active virtualization is limited to the
Hi-Mit remote roles. Whether another topology needs different polling remains an
open measurement question, not a reason to synthesize `0xF0` by default.

## OP93 / OP94 interval value (updated 2026-09-13)

Alessio's public capture and the reference installation both show the native
IDU-role OP93 -> ODU-role OP94 exchange. On this installation it normally recurs
every ~299.7 s, including while the compressor is idle:

    19 00 0D 01 01 01 00 93 ... CRC
    23 06
    23 00 2B 01 00 01 FF 94 ... CRC
    19 06

A focused 2026-09-12/13 analysis covered hundreds of OP93/OP94 exchanges. The
raw value in OP94 bytes 15..16 is not instantaneous: start/stop transients show
that it follows the **preceding OP93 request window**. Correlation against ODU
telemetry is also much stronger for the preceding-window mean load than for the
instantaneous sample; correlation with mean compressor current was ~0.995.

v0.5.2 preserves the protocol truth:

    op94_value_raw = (frame[15] << 8) | frame[16]

and tracks OP93 request interval, OP94 response latency, paired/unpaired count
and missing responses. A lost OP94 response does not make the next bucket a
10-minute quantity, therefore candidate power uses OP93-to-OP93 timing only.

Independent whole-unit metering strongly supports the candidate engineering
scale `1 raw ~= 1 Wh` for the interval. v0.5.2 therefore additionally exposes:

    electrical_energy_interval_candidate_wh = op94_value_raw
    electrical_power_avg_candidate_w = raw * 3600 / paired_OP93_interval_seconds

These names remain explicitly *candidate* because no published field definition
for OP94 establishes the unit formally.

Hisense section 10.9.4 documents that, with `Capcon` enabled and no external
power meter, electrical consumption is estimated from ODU inverter feedback plus
heater outputs. The estimated value can differ from actual whole-unit power, which
is consistent with the external-meter comparisons.

OP94 freshness remains separate from ordinary ODU F2 freshness.

## Hi-Mit-less AUX polling verified from physical captures

The physical Hi-Mit used AUX remote role `0x2F` approximately every 12 seconds:

    2F 00 0A CA A0 01 01 6C 00 0C
    79 06
    79 00 30 01 01 01 01 6C 3E ...
    2F 06

The final `2F 06` followed the AUX status by about 2 ms in representative
captures. v0.4.7 therefore sends the poll from Python/MQTT but generates the
response ACK in the ATmega `HNET_MONITORACK` hook. AUX byte 35 supplied the
validated DHW temperature (54 C in the reference sample).

## Verified on the current installation

- Hi-Mit System role: 0x29.
- System Controller role: 0x49.
- Auxiliary Hi-Mit role: 0x2F; current auxiliary controller: 0x79.
- IDU role: 0x19; ODU role: 0x23.
- ODU-controller request role: 0x3F; observed reply source: 0xF3.
- OP 0x61 = full System Controller status.
- OP 0x63 = incremental System Controller parameter update.
- OP 0x6B from 0x29 = Remote Command.
- PARAM 20: DHW STATUS, 0x80 ON / 0x00 OFF.
- PARAM 21: PUMP STATUS, 0x80 running / 0x00 stopped.
- PARAM 0/9: WRITE_LOCK1/2, 0x1F/0xFF locked and 0/0 unlocked.
- AUX byte 35 is DHW temperature on current frames.

## Hi-Mit-less ACK timing verified 2026-08-20

With the physical Hi-Mit disconnected, a 0x29 status request is accepted by 0x49, but every 0x49 data reply requires a prompt 0x29/0x06 ACK. Manual/MQTT-path ACKs arriving roughly 50-64 ms later did not stop retransmission. A local P1P2Monitor ACK scheduled with `writepacket(..., 2, 2, ...)` appears about 4-5 ms after the frame and is accepted.

The validated firmware rule on this installation is: for valid data frames from source 0x49 with control byte 0x00, emit `29 06` locally. This is intentionally installation-specific until tested on more H_SERIES systems. The physical Hi-Mit must remain disconnected while this rule is enabled to avoid duplicate-ACK collisions.

A clean full-status transaction produced the chained reply sequence OP61 -> OP65 -> OP65 -> OP60. Every frame was separately ACKed and the duplicate OP65 still occurred after the first OP65 had been ACKed, so it is treated as a real part of the sequence rather than an ACK retry. OP60/OP65 field semantics are not yet assigned.

The same local-ACK path was validated during a DHW Remote Command: 0x49 ACKed OP6B, emitted OP63 updates for locks/DHW/pump, and each update was closed by a local 0x29/0x06 ACK without retry storms.

## Delayed bridge/MQTT TX echoes observed 2026-08-24

P1P2MQTT reports local writes back on the raw RX topic. In a 149-write capture,
147 echoes were prompt, while two matching local frames arrived after 5.816 and
4.833 seconds. The previous 3-second echo window therefore misclassified one
local 0x29 keepalive as a physical Hi-Mit and temporarily disabled virtual mode.

v0.4.6 retains expected TX frames for 15 seconds by default. A matching delayed
frame is suppressed as a local echo, its latency is published, and an echo over
3 seconds increments a slow-echo counter. The firmware ACK conflict diagnostic
is a live state and returns to OFF after the configured physical-remote timeout.

## DHW cycle observation 2026-08-17

With DHW setpoint 55 C:

- heating/circulation started around the lower hysteresis region while DHW remained enabled;
- at DHW temperature 55 C, PARAM 8 changed 0 -> 1;
- production continued briefly and DHW temperature reached 56 C;
- PARAM 21 then changed 0x80 -> 0x00;
- IDU/AUX water flow changed from about 16 to 0;
- PARAM 8 later changed 1 -> 0.

Therefore v0.4 exposes PARAM 8 as `dhw_target_reached_candidate`; it is not treated as a generally proven semantic for C1/C2/Pool.

## CYCLE MODE

Current public protocol notes describe value 16 / bit 4 as a possible pump-enable/configuration flag and low bits as ECO mode flags. On this installation `cycle_mode_raw=16` remained present even when DHW production stopped. It must not be used as `DHW heating`.

## Active-service inference

The service classifier combines:

1. hydraulic activity (`pump_status_raw` and/or the freshest AUX/IDU flow-like value),
2. IDU `water_setpoint`,
3. System Controller C1/C2/DHW/pool setpoints,
4. documented C1/C2 enable bits and DHW status, plus the Remote Command POOL bit 4 (`0x08`) when observed.

POOL is the fourth bit of the Remote Command CYCLE ENABLE byte (mask `0x08`). What is still missing is a confirmed periodic System Controller field carrying the current POOL enable state. Therefore a last-observed physical Remote Command can raise pool inference confidence, while a startup with no observed POOL shadow remains lower confidence.

## Verified AUX water flow / WP1 command and experimental thermal power

Alessio's ADDRESS 242/OP6C table identifies frame byte 40 as WATER FLOW and byte
38 as WATER PUMP SPEED. Earlier releases interpreted byte 40 directly as L/min.
That engineering interpretation is superseded by the 2026-09-18 synchronized
controller test: raw 14 coexisted with approximately 1.391..1.410 m3/h on the
wired controller. v0.5.5 therefore restores `water_flow_raw` as the canonical
wire value and exposes only an explicitly-candidate `raw * 0.1 m3/h` conversion.

Hisense section 10.8.3 defines the EC WP1 input PWM (`n-P`): below 5% the pump
runs at maximum speed; from 5 to 60% speed decreases from maximum to minimum;
100% is standby. This exactly explains the observed AUX byte-38 pattern of 5
while circulating and 100 at rest. v0.5.2 exposes it as
`wp1_pwm_command_percent`; the v0.5.1 `water_pump_speed_raw` compatibility alias
is removed. The separate EC WP1 feedback (`o-P`/iPWM) has a different diagnostic
encoding and is not assumed to be this byte.

The experimental local thermal formula remains:

    kW = 4.186 * flow(L/min) * deltaT(K) / 60

But the decoded IDU inlet/outlet pair appears only about hourly. Therefore local
thermal integration remains opt-in (`thermal_metering_enabled: false` by
default). Hisense itself estimates capacity using flow and temperatures, so the
preferred future path is to identify the native capacity/power/COP values on the
bus.

AUX UNKNOWN1/2/3 keep their names. Alessio observed UNKNOWN1 and UNKNOWN3 change
when switching space heating -> DHW and UNKNOWN2 changing near the end of DHW,
but no exact 3-way-valve bit assignment is promoted without a decoded mapping.

## Corrected ODU F2 fields

Alessio's published ODU F2 layouts are authoritative for this platform. v0.5.0
used the wrong offsets for several ODU values. Correct 28-byte positions are:

    f[9]  outdoor temperature
    f[11] evaporator gas temperature
    f[13] discharge temperature
    f[15] IDU liquid temperature (Alessio explicitly marks uncertain)
    f[17] compressor frequency
    f[18] compressor current
    f[19] EVO %

For the 36-byte form the corresponding positions are f[17], f[19], f[21],
f[23], f[25], f[26], f[27].

The 2026-09-10 Cycle1 frame
`23001C010001FFF20310800E0122800F641F020C00000102F1D00077` therefore decodes
to outdoor 16 C, evaporator gas 14 C, discharge 34 C, candidate IDU liquid
15 C, compressor frequency 31 Hz, compressor current 2 A and EVO 12%. This is
fully coherent with the simultaneous low-load Cycle1 operation and shows that
the old zero current/frequency result was an offset error.

No ODU F2 field is currently presented as verified electrical power or energy.

## v0.4.2 installation profile

The physical controller is known to have an installation configuration for Cycle1,
Cycle2, DHW and Pool. None of the available captures/documentation proves the exact
periodic H-NET field carrying those presence bits, so v0.4.2 deliberately separates
**service presence** from **service enabled/active state**.

`auto` presence can only be promoted by positive evidence (enabled bit, room-enable
bitmap, high-confidence active-service inference, or a Remote Command enable bit).
It never infers absence from a zero setpoint, a disabled state, or lack of traffic.
Explicit config false is authoritative and also suppresses HA discovery and control.
For the current installation Pool is explicitly absent; its command bit is 0x08.

## OP60 / OP65 decoding added in v0.4.5

OP60 is treated as the System Controller installation profile. Differential tests
from Alessio's published captures establish: service-flags bit 0x20 = DHW,
service-flags bit 0x80 = Pool, and cycle-flags bit 0x80 = Cycle2. The cycle-flags
0x40 bit is a strong Cycle1-presence inference because it is set in both known
C1 installations, but absence is not inferred from that bit until a direct C1
configuration differential is captured.

OP65 is treated as the controller limit profile. The public table explicitly
labels the C1 HEAT and C2 HEAT min/max pairs; neighboring COOL/DHW/Pool pairs
are published as candidates rather than silently promoted to proven semantics.
The latest valid OP60/OP65 raw frames are persisted locally because these frames
are rare and are not guaranteed to be resent after a daemon restart.

## External references

### Alessio Valeri — Hisense H-Link Protocol documentation/wiki

Public protocol research and documentation by Alessio Valeri have been used as
an external reference and comparison source during protocol analysis:

<https://dev.alessiovaleri.it/projects/hisense-h-link-protocol/wiki>

Individual mappings in this repository are classified independently according
to evidence collected from H-NET captures, controlled tests and cross-checks.
Where a mapping or field layout is taken directly from, or specifically
corroborated by, Alessio's published work, the relevant technical notes retain
that attribution.

### P1P2MQTT bridge — Arnold

The P1P2MQTT bridge provides access to the raw H-NET/P1P2 traffic consumed by
`hnet2mqtt`. The bridge firmware, its maintenance and any firmware-specific
patches are outside the scope of this repository and remain part of the
P1P2MQTT project.
