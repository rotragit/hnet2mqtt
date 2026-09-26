# Project history and discovery log

This document reconstructs the technical evolution of HNET / `hnet2mqtt` from the first documented decoder/control releases through v0.5.6. It records not only what was discovered, but also the mistakes that were corrected and the design decisions that followed from them.

## 1. Project objective and initial constraints

The project started from passive observation of Hisense Hi-Therma H-NET/P1P2 traffic with three goals:

1. decode useful operating state without inventing semantics for unknown bytes;
2. publish the state reliably through MQTT/Home Assistant;
3. eventually replace the physical Hi-Mit controller for selected functions without impersonating the heat-pump IDU/ODU and without corrupting unknown state.

A central design rule emerged early: **captured wire values and engineering interpretations must remain separable**. Raw fields are kept whenever possible, while uncertain meanings use explicit `candidate` names.

The current frame model is:

```text
SOURCE | CONTROL | LENGTH | PAYLOAD | CHECKSUM
```

No independent destination-address byte has been demonstrated. Peer relationships are inferred from request/reply/ACK sequences and opcode signatures, not from an assumed destination field.

The reference installation established these roles:

```text
0x29  Hi-Mit System remote role
0x49  System Controller
0x2F  Hi-Mit AUX remote role
0x79  AUX Controller
0x19  IDU role
0x23  ODU role
0x3F  ODU-controller request role
0xF3  observed ODU-controller reply source
```

The project deliberately virtualizes only the Hi-Mit-side roles. It does not originate the normal IDU↔ODU `0xF0` exchange and does not impersonate the physical IDU/ODU.

## 2. Foundation before v0.4: state, Remote Command and lock discipline

The foundational System Controller mappings were established before the current changelog series:

- `OP61` — full System Controller status.
- `OP63` — incremental `(parameter_id,value)` updates.
- `OP6B` from the Hi-Mit System role — Remote Command.
- System parameter `0` / `9` — write locks (`0x1F` / `0xFF` locked, `0/0` unlocked).
- parameter `20` — DHW status (`0x80` on, `0x00` off).
- parameter `21` — pump status (`0x80` running, `0x00` stopped).

The write path evolved around a conservative rule: a generated Remote Command must preserve observed state that the decoder does not understand. If a required shadow value is unknown, a write is safer to reject than to zero an unrelated feature.

A transaction therefore became conceptually:

```text
fresh authoritative status
    -> lock
    -> send command while preserving unrelated state
    -> observe controller state change
    -> unlock using freshest observed state
    -> verify unlocked state
```

That distinction later became critical when transport ACKs and bridge TX echoes were understood more completely.

## 3. v0.4.0 — first energy/state integration layer

v0.4.0 introduced persistent experimental thermal-energy integration from decoded water flow and delta-T, plus per-service buckets for DHW, Cycle1, Cycle2, Pool and Unknown.

It also introduced active-service inference rather than equating a single flag with a running service. This was important because `cycle_mode_raw = 16` had initially looked tempting as a DHW-heating signal, but real DHW observations showed it remained set after production stopped. It was therefore demoted to `cycle_mode_pump_enable_candidate`.

A DHW cycle with setpoint 55 °C showed parameter `8` changing `0 -> 1` near target, followed by pump stop and later `1 -> 0`. The decoder therefore exposed it as `dhw_target_reached_candidate`, not as a universal proven semantic.

## 4. v0.4.1–0.4.2 — preserve Pool and separate installation topology from activity

A Remote Command differential established that Pool enable is bit `0x08` in the CYCLE ENABLE byte. The decoder began preserving the last observed Pool bit and refusing state-changing writes if the required Pool shadow was unknown.

v0.4.2 generalized the same conservative approach into an installation profile (`cycle1`, `cycle2`, `dhw`, `pool`) with tri-state `auto/true/false` semantics. Positive evidence can prove a service present; inactivity is never treated as proof of absence.

This separation between **service installed**, **service enabled**, and **service currently active** remains fundamental.

## 5. v0.4.3 — make evidence durable

The project added append-only NDJSON capture with daily rotation. Captures include:

- raw bridge RX payloads;
- parsed frame and checksum validity;
- decoded MQTT publications;
- incoming MQTT commands;
- intended bus TX frames.

This changed reverse engineering from ad-hoc terminal observation into replayable evidence. Long unattended captures and replay regression tests became part of the normal workflow.

## 6. v0.4.4 — validated Hi-Mit-less System transport

With the physical Hi-Mit disconnected, it became clear that System Controller data frames from `0x49` require a prompt `29 06` ACK. MQTT/Python-path ACKs arriving roughly 50–64 ms later were too slow and caused retransmissions.

A local P1P2Monitor/ATmega `HNET_MONITORACK` hook generating the ACK in roughly 4–5 ms was accepted. Representative physical Hi-Mit ACKs were around 2 ms. This led to firmware-local ACK ownership and suppression of duplicate Python/MQTT ACKs.

The project also learned to distinguish a firmware-generated local `29 06` from evidence that a physical Hi-Mit was present.

A fresh-status pre-write request was added, allowing one Home Assistant action to queue while OP61 and its supplemental chain were received before the command transaction continued.

## 7. v0.4.5 — OP60/OP65 controller profile

`OP60` was identified as installation topology/configuration data and `OP65` as controller limits/profile data. The decoder stores the raw frames and caches the most recent valid profile on disk.

The useful consequence is that rare configuration frames can survive daemon restarts without being confused with live operational measurements. High-confidence HEAT limits can constrain Home Assistant controls, while uncertain adjacent COOL/DHW/Pool fields remain candidates.

## 8. v0.4.6 — delayed TX echoes are not physical traffic

P1P2MQTT echoes locally transmitted frames back on the raw RX topic. A long capture found two local echoes arriving after 4.8 and 5.8 seconds, beyond the old 3-second recognition window. Those late echoes had been falsely classified as physical Hi-Mit activity.

The solution was a longer configurable TX-echo window, latency diagnostics, and a live rather than permanent ACK-conflict state.

This finding later motivated an even stronger self-origin ledger in v0.5.4.

## 9. v0.4.7 — reproduce AUX polling safely

Physical captures established the Hi-Mit AUX poll sequence approximately every 12 seconds:

```text
2F 00 0A CA A0 01 01 6C 00 0C
79 06
79 ... 6C 3E ... status
2F 06
```

As with the System role, the final ACK must be fast. The firmware hook was extended to generate `2F 06` locally for `0x79` data. Python sends the poll; the ATmega owns the timing-critical ACK.

This made regular AUX telemetry available without a physical Hi-Mit and established byte 35 as DHW temperature on the reference frames.

## 10. v0.4.8 — freshness matters as much as the value

A key debugging episode showed IDU telemetry on the reference installation arriving only about hourly. Old retained 26/28 °C readings had been mistaken for current DHW temperatures until a fresh sample appeared.

v0.4.8 therefore:

- clears volatile retained observations at process startup;
- publishes per-source age/freshness;
- makes Home Assistant availability depend on source freshness;
- prevents stale/zero flow from entering local thermal integration;
- fixes AUX polling so it resumes after a completed transaction.

This release established a general rule: **a numerically plausible value is not useful without provenance and freshness**.

## 11. v0.5.0 — discover the native OP93/OP94 energy exchange

A recurring IDU `OP93` request followed by ODU `OP94` response was identified at about 299.7-second cadence. v0.5.0 exposed the relevant raw OP94 field and initially experimented with interpreting it as energy for the preceding interval.

The release also consolidated the P1P2MQTT firmware changes needed for the reference H_SERIES installation: the read-back `ERROR_BE` workaround, receive buffer increase to 81 bytes, and early System/AUX local ACKs.

## 12. v0.5.1 — correct ODU F2 offsets and become more conservative about OP94

Comparison with Alessio Valeri's published ODU F2 layout showed that v0.5.0 used wrong offsets for several values. The corrected 28-byte mapping became:

```text
f[9]   outdoor temperature
f[11]  evaporator gas temperature
f[13]  discharge temperature
f[15]  IDU liquid temperature candidate
f[17]  compressor frequency
f[18]  compressor current
f[19]  EVO %
```

The old OP94 `raw == Wh` interpretation was temporarily withdrawn because a roughly 300-second reporting cadence alone does not prove an energy unit.

The AUX `WATER PUMP SPEED` field was also clarified through Hisense EC WP1 documentation: the PWM command is counter-intuitive. Values below/around 5% correspond to the high/max-speed end, while `100%` is standby. It is therefore a command/PWM value, not literal pump-speed percentage.

## 13. v0.5.2 — OP94 becomes a strong interval-energy candidate

A focused multi-hour capture tracked every OP93 request and OP94 response. Start/stop transients showed the 16-bit OP94 field follows the **preceding OP93-to-OP93 window**, not the instantaneous load at the reply.

The extraction is:

```text
op94_value_raw = (frame[15] << 8) | frame[16]
```

Correlation with preceding-window mean compressor current reached about 0.995. Independent whole-unit metering strongly supported an engineering scale of approximately `1 raw ~= 1 Wh` per interval.

The decoder therefore reintroduced explicit candidate values:

```text
electrical_energy_interval_candidate_wh
electrical_power_avg_candidate_w
```

with validity/pairing diagnostics. Lost OP94 responses do not cause the next bucket to be stretched across two periods; only paired OP93 request intervals are used as the power basis.

## 14. v0.5.3 — preserve unknown System state instead of discarding it

A full OP61 frame contains 38 parameter slots, IDs 0..37. Earlier versions decoded only 0..22. v0.5.3 began retaining 23..37 raw and preserving arbitrary OP63 parameter IDs.

Cycle1/2 Water ECO could then be exposed read-only from known CYCLE MODE low bits.

More importantly, the write-preservation guard was expanded: if an unmapped non-zero System parameter or room-ECO state is active, normal state-changing writes are blocked rather than risking loss of unknown state.

## 15. v0.5.4 — controller clock, Favourite modes and strict command-origin handling

### Packed OP93/OP94 controller datetime

The four bytes shared by OP93 and OP94 were decoded as a packed local controller date/time:

```text
year   = 2000 + (b0 & 0x7F)
month  = ((b0 >> 7) << 3) | (b1 & 0x07)
day    = (b1 >> 3) & 0x1F
hour   = b2 & 0x1F
minute = b3 & 0x3F
```

The controller clock was one hour behind host CEST in the observed summer capture, so the decoder intentionally assigns **no timezone** rather than silently adding an hour.

### Favourite OP90

Controlled ON/OFF tests established:

```text
Quiet ON   19000F010101009000000700000099
Quiet OFF  19000F01010100900000000000009E
Night ON   19000F0101010090004B00000000D5
Night OFF  19000F01010100900000000000009E
```

Thus Quiet uses `frame[10]=0x07`, Night uses `frame[9]=0x4B`, and the all-zero payload represented OFF in both tests. These are read-only observations; no synthetic OP90 write is implemented.

### Auto Heat correction

A controlled test produced:

```text
ON   49000C01010100633E1688CE
OFF  49000C01010100633E1680C6
```

System parameter 22 therefore changes `0x80 -> 0x88 -> 0x80`; bit `0x08` is **Auto Heat** on the reference installation. An earlier same-day experiment had labelled it `dhw_boost_candidate`; that interpretation was withdrawn.

DHW Boost, Holiday and Favourite Locking produced no dedicated immediate H-NET frame in the controlled tests. Locking was confirmed as local panel/child lock, unrelated to the Hi-Mit write locks. DHW Boost remains open pending an active-DHW test.

### ACK is not state confirmation

A stronger non-consuming self-origin ledger was added because an exact locally emitted frame can reappear after the short latency echo entry has already been consumed. Such a frame must not become physical-remote evidence or observed machine state.

The transaction invariant was made explicit:

```text
requested command != transport ACK != confirmed state
```

Only subsequent authoritative controller observation confirms the requested state.

## 16. v0.5.5 — sparse events, flow correction and corrected-COP candidate

### Sparse IDU event stream

Synchronized wired-controller screenshots and H-NET captures established that variable-length IDU event frames carry one-byte `(parameter_id,value)` pairs. On the reference installation:

```text
0x05  IDU gas temperature                  CONFIRMED
0x07  IDU liquid temperature               CONFIRMED
0x08  water outlet temperature             CONFIRMED
0x09  water inlet temperature              CONFIRMED
0x0A  native thermal-output quantity       STRONG CANDIDATE
```

The first four solve the freshness problem of the older slow IDU telemetry path.

Integrating `0x0A` piecewise-constant with scale `0.05 kW/raw` produced about **16.78 kWh** through the 2026-09-19 snapshot, versus **17.0 kWh Output Total(Day)** on the wired controller. This is excellent agreement but remains a candidate until validated over additional complete days.

### Sparse ODU events

ODU event parameter `0x11` tracks F2 compressor frequency at much higher cadence and is now used as the live compressor-frequency source. `0x0F` tracks the F2 liquid-temperature candidate. Unknown IDs are retained raw for future fan/RPM discovery.

### Correct the AUX water-flow interpretation

The earlier direct `f[40] == L/min` interpretation was disproved by synchronized controller readings: raw `14` coexisted with approximately **1.391–1.410 m3/h** on the wired controller.

The wire field is therefore canonical `water_flow_raw`; `raw * 0.1 m3/h` is exposed only as an engineering candidate. The flow field remains very useful as a **circulation present / absent** discriminator even while its precise physical encoding is unresolved.

### Residual electrical loads and corrected COP

Independent whole-unit power measurements showed approximately:

```text
true standby                                  ~8 W
circulation present, compressor stopped       ~99 W whole-unit
```

The remaining difference between OP94 daily energy and the external meter was of the same order as the AHZ-044 outdoor-fan load. The reference profile therefore adds a configurable fan fallback of 82 W while compressor frequency is non-zero.

The candidate corrected electrical energy is conceptually:

```text
OP94 interval energy
+ standby/circulation residual energy
+ outdoor-fan fallback energy
```

while thermal energy is integrated from `0x0A`.

For the 2026-09-19 snapshot the model produced approximately:

```text
thermal 0x0A candidate       16.78 kWh     (wired controller: 17.0 kWh)
OP94 electrical               4.581 kWh
circulation residual          0.329 kWh
standby residual              0.130 kWh
fan fallback                  0.260 kWh
corrected electrical          5.300 kWh     (external meter: 5.30 kWh)
```

The electrical agreement is partly a calibration result because the 82 W fan fallback was derived from the same day's residual. It is **not independent validation**. The next improvement is to decode fan step/RPM and replace the fixed fallback with a dynamic model.

## 17. 2026-09-20 — full-day 2026-09-19 reconstruction

The complete 00:00–24:00 raw bridge capture for 2026-09-19 contains 58,312 lines and confirms six `0x0A` production segments. Piecewise integration with the current 0.05 kW/raw candidate gives **23.405 kWh** for the full day and reproduces the earlier 17.148 kWh partial result exactly through 19:39. This rules out an integrator arithmetic error as the reason for later disagreement with the panel.

The wired panel history itself was found to be temporally unreliable: fixed date labels showed different values across observations and earlier screenshots contained non-zero future-dated bars. Therefore panel history is no longer used as a calendar-aligned truth source until a clean clock-stable day is captured.

A new observation is that AUX flow continues for about 2–3.4 minutes after each `0x0A -> 0` transition. Across the day these post-run tails total about **14.4 minutes**. An exploratory hydraulic estimate over only those tails is ~1.383 kWh and would bring the full-day thermal estimate close to the later 24.9 kWh panel value, but this remains a hypothesis because the flow scale is not confirmed and the panel date history is unstable.

On the electrical side the complete-day OP94 sum is **6.439 kWh**; applying the current AHZ-044 residual profile gives approximately **7.402 kWh corrected electrical energy**.

Detailed evidence is recorded in `Validation/VALIDATION_V055_FULL_DAY_20260919.md`.

## 18. v0.5.6 — native OP64 Output energy

A controlled DHW run on 2026-09-21 resolved the panel `Energy Data -> Output` path. System Controller OP64 frames recur at about 30-minute cadence and contain the packed controller-local date/time plus a one-byte bucket at `frame[16]`.

The decisive observation was:

```text
pre-test OP64 daily sum       14.4 kWh
controlled DHW bucket 1       2.7 kWh   (raw 27)
controlled DHW bucket 2       3.3 kWh   (raw 33)
post-test OP64 daily sum      20.4 kWh
wired controller Output(Day) 20.4 kWh
```

The panel briefly showed 17.1 kWh at shutdown and then 20.4 kWh a few minutes later. OP64 explains this exactly: the second 3.3 kWh bucket had not yet closed when the first screenshot was taken.

The decoder therefore promotes `OP64 frame[16] * 0.1 kWh` to the preferred native thermal-energy source on the reference installation, with retransmission-safe persistent daily aggregation. IDU event `0x0A` remains a thermal-power candidate rather than the authoritative daily-energy path.

Detailed evidence is in `Validation/VALIDATION_V056_OP64_20260920_21.txt` and `Validation/VALIDATION_V056_DHW_20260921.md`.

## 19. Current philosophy

The project now has four separate layers of truth:

1. **wire truth** — exact frames/raw bytes and source timing;
2. **decoded semantics** — mappings demonstrated by controlled evidence;
3. **engineering candidates** — physically plausible transforms such as OP94 Wh, `0x0A * 0.05 kW`, or raw-flow scaling;
4. **installation calibration** — residual power values measured on a specific machine.

Keeping those layers distinct is what allows the decoder to become more useful without turning hypotheses into protocol facts.


## 19. v0.5.7 — cross-installation semantic correction

Synchronized monobloc/split observations promoted IDU 0x06 as DHW temperature and 0x08 as PHEX outlet, confirmed the coarse flow quantity shared by AUX OP6C f[40] and IDU OP9F f[20], and disproved the former ODU F2 IDU-liquid label. Later DHW dynamics also showed that IDU 0x0A could not be treated as a universal instantaneous thermal-power value despite its earlier day-integral correlation. OP64 therefore became the sole native thermal-energy basis for runtime COP views.
