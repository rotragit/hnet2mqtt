# hnet2mqtt v0.5.7

External Hisense/Hitachi H-NET/HBS decoder and MQTT/Home Assistant bridge for
P1P2MQTT H_SERIES installations.

`hnet2mqtt` consumes the raw H-NET traffic already exposed by the bridge and
publishes decoded MQTT topics, diagnostics, experimental energy estimates and
Home Assistant MQTT Discovery entities. The P1P2MQTT firmware and any firmware
patches are deliberately **outside this repository** and remain the responsibility
of the bridge/firmware project.

Protocol work is evidence-driven. Mappings are documented as confirmed, candidate
or unknown; experimental energy coefficients are not Hisense specifications.
Raw capture corpora are also kept outside the Git repository; validation results
and small evidence extracts are retained under `Documentation/Validation/`.

v0.5.7 builds on v0.5.6 and consolidates the cross-installation telemetry findings from the 2026-09-23..26 synchronized captures while retaining native OP64 Energy Data Output as the canonical thermal-energy path.

## Repository boundary

This repository contains the external decoder only. It does **not** contain or
distribute P1P2MQTT firmware modifications. For active Hi-Mit replacement, use a
bridge firmware build known to provide the required H_SERIES behaviour and fast
local ACK handling, and follow the firmware maintainer's instructions. Passive
monitoring does not require `hnet2mqtt` to write to H-NET.

For development, release and patch workflow see `DEVELOPMENT.md`.



## What is new in v0.5.7

- Promotes sparse/full IDU `0x06` to confirmed DHW tank temperature.
- Corrects IDU `0x08` to confirmed PHEX outlet temperature; the old generic `water_out_temperature` sparse label is withdrawn.
- Publishes IDU `0x03` as the active/operational water target (`active_water_target`), distinct from a stored user setpoint.
- Confirms AUX OP6C `f[40]` and IDU OP9F `f[20]` as the same coarse WATER FLOW quantity. The wire byte remains canonical; `raw * 0.1 m3/h` is exposed only as `*_water_flow_m3h_approx`.
- Withdraws `0x0A * 0.05 kW/raw` as a reliable instantaneous thermal-power mapping. `0x0A` remains available as raw evidence only.
- Withdraws the former ODU F2 `f[15]/f[23] = IDU liquid temperature` candidate and the sparse ODU `0x0F` semantic alias; both values remain available as raw evidence.
- Renames the OP64 daily sum to `thermal_output_today_from_intervals_kwh` to state explicitly that it is reconstructed from 0.1 kWh quantized buckets. Multi-day validation shows this sum can differ by a few tenths from the controller's internally accumulated `Total(Day)`.
- Candidate COP views now use OP64 thermal energy; the historical `0x0A`-based COP entities are withdrawn.

## What was new in v0.5.6

- Decodes System Controller `OP64` native Energy Data Output buckets.
- Reuses the packed controller-local timestamp decoder already validated for OP93/OP94.
- Publishes `frame[16]` as the native Output bucket with confirmed scale `0.1 kWh/raw`.
- Persists controller-dated bucket identities and daily totals so duplicate/retransmitted OP64 frames and daemon restarts do not double-count energy.
- Adds native thermal Output interval/day Home Assistant entities and native-thermal COP views using the existing OP94/residual electrical model.
- Keeps IDU event `0x0A` as raw evidence only; v0.5.7 withdraws the former `0.05 kW/raw` instantaneous-power interpretation. OP64 is the native daily thermal-energy source.
- Adds an offline `op64_replay_check.py` tool and records the 2026-09-20/21 replay validation under `Documentation/Validation/`.

Controlled 2026-09-21 validation is exact at the displayed 0.1 kWh resolution: the pre-test OP64 buckets sum to `14.4 kWh`; the controlled DHW run adds `2.7 + 3.3 = 6.0 kWh`; the resulting `20.4 kWh` equals the wired-controller `Output(Day)` value.

## Historical v0.5.5 changes (superseded where noted)

- Decodes the sparse IDU `(parameter_id,value)` stream and promotes the validated live fields: `0x05` IDU gas temperature, `0x07` IDU liquid temperature, `0x08` water outlet, `0x09` water inlet. Unknown event parameters are retained as raw evidence.
- v0.5.5 exposed IDU parameter `0x0A` as a `0.05 kW/raw` thermal-power candidate. **Superseded by v0.5.7:** only `thermal_output_0a_raw` remains.
- Decodes short ODU parameter events: `0x11` is promoted to live compressor frequency. **Superseded by v0.5.7:** `0x0F` is now raw-only after withdrawal of the former F2 liquid-temperature label.
- Corrects AUX `f[40]`: it is flow-related but is **not** literal L/min. v0.5.5 publishes the wire value as `water_flow_raw` and a coarse `water_flow_m3h_approx` using a configurable default scale of `0.1 m3/h/raw`.
- Adds monobloc residual electrical profiles. In v0.5.7 the AHZ-044 profile retains 8 W standby, 99 W whole-unit circulation state and 82 W ODU-active residual; the old `0x0A` thermal scale is removed.
- Adds candidate electrical/residual accounting. In v0.5.7 COP uses OP64 thermal energy; the old `0x0A` thermal kWh/COP views are withdrawn.
- No split-system residual profile is validated in v0.5.5. Split installations may intentionally run the estimator with explicit numeric overrides for comparison; see `examples/split_energy_experimental.yml`.

The candidate COP estimator is disabled by default in the generic config. To enable it for the reference monobloc, set:

```yaml
unit:
  topology: monobloc
  model: AHZ-044HCDS1

energy:
  candidate_cop:
    enabled: true
```

Explicit numeric settings under `energy.candidate_cop` override the model profile.

## What is new in v0.5.4

### Controller date/time and OP94 energy buckets

The four bytes carried by native IDU OP93 and repeated at the start of ODU OP94
are decoded as a packed controller-local clock:

    year   = 2000 + (b0 & 0x7F)
    month  = ((b0 >> 7) << 3) | (b1 & 0x07)
    day    = (b1 >> 3) & 0x1F
    hour   = b2 & 0x1F
    minute = b3 & 0x3F

This layout was checked across the 2026-09-12..18 capture corpus, including
minute progression and date rollover. High flag bits in the hour/minute bytes
remain uninterpreted. No timezone offset is attached because the observed
controller clock is not identical to Europe/Rome summer wall time.

New topics include:

    hisense_hnet/diagnostic/op93_controller_datetime
    hisense_hnet/diagnostic/op94_controller_datetime
    hisense_hnet/diagnostic/op94_timestamp_matches_op93
    hisense_hnet/energy/electrical_bucket_datetime

The existing `electrical_energy_interval_candidate_wh` and
`electrical_power_avg_candidate_w` remain explicitly candidate engineering
units. v0.5.4 does not turn OP94 into an instantaneous-power field.

### ECO, Auto Heat, Quiet Mode and Night Mode

Controlled Favourite-menu tests establish:

    Quiet ON : 19 00 0F 01 01 01 00 90 00 00 07 00 00 00 99
    Quiet OFF: 19 00 0F 01 01 01 00 90 00 00 00 00 00 00 9E

    Night ON : 19 00 0F 01 01 01 00 90 00 4B 00 00 00 00 D5
    Night OFF: 19 00 0F 01 01 01 00 90 00 00 00 00 00 00 9E

Both receive the normal ODU-role `23 06` ACK. OP90 is event-driven: after a
process restart Quiet/Night remain unknown until an OP90 frame is observed.
The daemon does not synthesize OP90 writes.

Auto Heat was toggled ON/OFF and produced System OP63 parameter 22 transitions:

    49 00 0C 01 01 01 00 63 3E 16 88 CE   # ON
    49 00 0C 01 01 01 00 63 3E 16 80 C6   # OFF

Therefore `water_pump_config_raw & 0x08` is exposed as `auto_heat_enabled`.
This corrects the temporary local experiment that had labelled the same bit as
DHW Boost. Because the originating Auto Heat write frame has not been mapped,
normal Remote Command writes are conservatively blocked while Auto Heat is ON.

Cycle 1/2 Water ECO states retained from v0.5.3 are now also exposed through
Home Assistant discovery. v0.5.4 adds HA binary sensors for Water ECO, Auto
Heat, Quiet Mode and Night Mode.

Holiday and panel `Locking` produced no dedicated H-NET frame in the controlled
Favourite test. The panel Locking item is the local child/panel lock and is not
the Hi-Mit remote lock mechanism. DHW Boost also produced no immediate dedicated
frame; its behavior remains deliberately unmapped until it can be tested during
active DHW production.

### Self-origin and command confirmation

P1P2MQTT can report frames written by hnet2mqtt back on the RX topic. v0.5.4
keeps the existing one-shot echo matcher for latency diagnostics and adds a
longer non-consuming self-origin ledger (`self_origin_window_seconds`, default
60 s). A duplicate/delayed exact frame that was emitted locally is not allowed
to become physical-remote evidence, Remote Command shadow state, or observed
machine state after the first echo entry has been consumed.

The control transaction rule is explicit:

    requested command != transport ACK != confirmed state

An ACK records reception only. A requested state is confirmed exclusively when
an authoritative System Controller OP61/OP63 observation matches the request.
If that never happens, the fail-safe unlock is built from the freshest observed
state rather than from the unconfirmed requested state.

## Retained from v0.5.3

- Full OP61 parameters 0..37 plus arbitrary OP63 raw IDs.
- Conservative preservation guard for unmapped active System state.
- Read-only Cycle 1/2 Water ECO decode.
- Existing firmware-local ACK ownership and transactional write flow.

## Retained from v0.5.2

- OP93/OP94 pairing, candidate interval Wh/W telemetry and freshness diagnostics.
- Canonical AUX water flow and WP1 PWM command semantics.
- OP60 topology and OP65 controller limits/profile cache.
- Existing transactional `fresh status -> locked command -> verify -> unlock`
  control path and firmware-local System/AUX ACK handling.
- Release-manifest MQTT cleanup and rollback tooling.

## Retained from v0.5.0

- Passive recognition of the native periodic IDU `OP93` -> ODU `OP94` exchange;
  hnet2mqtt does not generate OP93.
- Raw OP94 payload/counter publication and cadence/freshness diagnostics.
- Operation with bridge-side H_SERIES read-back handling and fast local System/AUX ACK support. Firmware changes are maintained outside this repository.
- Dynamic protocol-role learning and the verified transactional
  `fresh status -> locked command -> verify -> unlock -> verify` control path.

## Retained from v0.4.8

- Clears volatile retained state, telemetry and derived observations once at process startup. Thermal counters are loaded only when the experimental thermal metering path is explicitly enabled.
- Adds per-source freshness diagnostics and uses them as a second Home Assistant
  availability condition for System, AUX, IDU, ODU and ODU-controller telemetry.
- Keeps unknown/raw reverse-engineering fields on MQTT and in group JSON without
  creating dozens of misleading Home Assistant entities.
- Keeps the AUX-polling transaction fix and zero/invalid/stale-flow thermal
  metering safeguards introduced in v0.4.8.

## Retained from v0.4.7

- Reproduces the physical Hi-Mit AUX request `2F 00 0A CA A0 01 01 6C 00 0C`
  at the observed 12-second cadence.
- Extends the ATmega fast-ACK hook so `0x79` AUX data is acknowledged locally
  as `2F 06`, matching the captured physical Hi-Mit timing.
- Classifies firmware-local AUX ACKs without treating them as a physical remote.
- Detects a non-local `0x2F` query as physical Hi-Mit activity and inhibits
  virtual takeover to avoid collisions.
- Refuses AUX polling unless `firmware_auto_ack_aux: true` is explicitly set.
- Publishes telemetry and energy entities to Home Assistant only after a valid
  value has actually been observed, eliminating permanently unknown entities.
- Adds AUX polling/status/ACK diagnostics.

## Retained from v0.4.6

- Expected local TX echoes remain recognizable for a configurable 15-second window instead of only 3 seconds.
- Echoes slower than 3 seconds are suppressed normally but counted in diagnostics.
- `firmware_auto_ack_conflict` now represents the live state and returns to OFF after the physical-remote timeout.
- New diagnostics: `tx_echo_latency_ms`, `tx_echo_max_latency_ms`, `tx_echo_slow_count`, and `tx_echo_window_seconds`.
- Offline regression coverage reproduces the 5.816-second delayed echo observed on the reference installation.

## Retained from v0.4.5

- Supports a firmware-local H-NET ACK mode (`virtual_remote.firmware_auto_ack`) for replacing the physical Hi-Mit.
- Firmware-generated `0x29 0x06` ACKs seen on the raw MQTT topic are classified as local bridge ACKs and no longer make the daemon think a physical Hi-Mit is present.
- Python/MQTT software ACK is suppressed whenever firmware-local ACK mode is enabled, preventing double ACKs.
- A single HA/MQTT control request can now do `fresh OP61 -> locked write -> verify -> unlock -> verify`; it is queued automatically while the fresh OP61 and its supplemental reply chain complete.
- OP `0x60` is decoded as the installation topology/configuration profile while preserving the complete raw payload.
- OP `0x65` is decoded as the controller-limit profile; documented C1/C2 HEAT limits are trusted, while adjacent COOL/DHW/Pool fields remain explicitly candidates.
- The latest valid OP60/OP65 frames are cached locally so rare configuration data survives daemon restarts.
- Home Assistant discovery can remove services decoded absent from OP60 and use high-confidence learned HEAT limits for C1/C2 controls.
- Adds `config.himitless.example.yml` for the validated 0x29/0x49 installation.

### Bridge-firmware requirement for Hi-Mit-less operation

The physical Hi-Mit should remain disconnected while a virtual remote owns the
same roles. Active Hi-Mit replacement depends on bridge-side H_SERIES support,
including sufficiently large receive buffering and fast local ACK handling for
the System and AUX controller frames. Those firmware modifications are **not
distributed by hnet2mqtt**; obtain the appropriate firmware/build instructions
from the P1P2MQTT maintainer.

On the reference installation the working firmware System ACK appears about
4-5 ms after the controller frame. Representative physical Hi-Mit captures show
roughly 2 ms, while the larger historical AUX replay corpus has a 3.538 ms median.
MQTT/Python ACKs around 50-64 ms were too slow.

Do **not** enable both a physical Hi-Mit and the same virtual ACK ownership until
coexistence has been explicitly tested. `mqtt_ack_experimental` should remain
`false`.

The AUX sequence is:

    2F ... 6C 00 request
    79 06
    79 ... 6C 3E ... status
    2F 06

The successful OP61 sequence was observed as:

    29 ... 61 request
    49 06
    49 ... 61 ...
    29 06
    49 ... 65 ...
    29 06
    49 ... 65 ...
    29 06
    49 ... 60 ...
    29 06

The numeric address pairs above are verified on the reference installation but
are not assumed universal. The daemon continues to learn roles dynamically.

## Monitoring retained from v0.4

- The experimental local thermal power/energy integrator remains available only
  as an opt-in diagnostic path; it is disabled by default.
- Active-service inference with confidence and explanation remains unchanged.
- DHW production-state inference is separated from simple `dhw_enabled`.
- `PARAM 8` remains `dhw_target_reached_candidate`; `cycle_mode_raw` bit 4
  remains only `cycle_mode_pump_enable_candidate`.
- Raw 0xF3 ODU-controller C0/C1 replies remain published for future correlation.
- MQTT/HA availability remains `syncing` until a fresh OP61 status is received.
- Paho callback and main tick paths remain serialized with an `RLock`.
- Control writes can require a fresh full OP61 status and resume automatically
  after the controller response chain settles.
- Internal append-only NDJSON capture, daily rotation and TX-echo diagnostics are
  unchanged.

## OP94 interval value

Roughly every five minutes the reference installation shows a native IDU OP93
request followed about 70 ms later by an ODU OP94 reply. hnet2mqtt passively
observes this traffic; it does **not** originate OP93.

Relevant topics include:

    hisense_hnet/telemetry/odu/op94_value_raw
    hisense_hnet/telemetry/odu/op94_payload_hex
    hisense_hnet/telemetry/odu/op94_seen_count
    hisense_hnet/diagnostic/op93_seen_count
    hisense_hnet/diagnostic/op93_interval_seconds
    hisense_hnet/diagnostic/op94_response_latency_ms
    hisense_hnet/diagnostic/op94_missing_response_count
    hisense_hnet/diagnostic/op94_bucket_basis_seconds
    hisense_hnet/diagnostic/op94_bucket_basis_valid
    hisense_hnet/energy/electrical_energy_interval_candidate_wh
    hisense_hnet/energy/electrical_power_avg_candidate_w
    hisense_hnet/energy/op94_candidate_valid

The stable raw extraction remains:

    op94_value_raw = (frame[15] << 8) | frame[16]

The 2026-09-12/13 capture contains hundreds of exchanges at about 299.7 s,
including long idle periods where OP94 remains zero. Across active transients the
raw value correlates far better with the **preceding five-minute** ODU load than
with the instantaneous sample; correlation with preceding-window mean compressor
current was about 0.995. Start/stop transitions show the same interval lag.

For a paired OP94, v0.5.2 therefore publishes an explicitly-candidate interval
energy using the current best scale `1 raw ~= 1 Wh`. Candidate average power is:

    P_candidate[W] = raw * 3600 / paired_OP93_interval_seconds

The time basis is the interval between native OP93 requests. If an OP94 response
is missed, the next OP94 is **not** divided by the longer OP94-to-OP94 gap. A
first sample without a prior OP93 interval, or an implausible OP93 interval, is
marked invalid for candidate power.

Hisense documentation independently confirms that the controller can estimate
electrical consumption from ODU inverter feedback plus electric-heater outputs
when no external meter is configured. The exact protocol field definition for
OP94 is still unpublished, so the Wh scale remains candidate rather than being
promoted to a definitive meter.

OP94 freshness is separate from ordinary ODU F2 telemetry freshness.

## AUX water-flow raw field and WP1 PWM command

Alessio's OP6C layout identifies AUX byte 40 as WATER FLOW and byte 38 as WATER
PUMP SPEED. v0.5.5 corrects the engineering interpretation of byte 40 after
synchronized comparison with the wired controller:

    hisense_hnet/telemetry/aux/water_flow_raw
    hisense_hnet/telemetry/aux/water_flow_m3h_approx
    hisense_hnet/telemetry/aux/wp1_pwm_command_percent

`water_flow_l_min` is withdrawn. On the reference installation, raw 14 was seen
while the wired controller displayed approximately 1.391..1.410 m3/h, so the
default coarse approximation is `raw * 0.1 m3/h`. It is intentionally labelled
candidate because the three-decimal display resolution is not present in the raw
byte and the exact conversion/filtering remains under investigation.

Do not read the WP1 PWM number as literal pump speed. Hisense defines EC WP1
input PWM (`n-P`) as: `<5%` maximum speed, `5-60%` decreasing from maximum toward
minimum, and `100%` standby.

## Corrected ODU F2 telemetry

The published Alessio layout gives these verified offsets.

28-byte F2:

    frame[9]  outdoor temperature
    frame[11] evaporator gas temperature
    frame[13] discharge temperature
    frame[15] IDU liquid temperature candidate (Alessio marks this uncertain)
    frame[17] compressor frequency
    frame[18] compressor current
    frame[19] EVO opening

36-byte F2: the same fields are shifted by eight bytes:

    frame[17], frame[19], frame[21], frame[23], frame[25], frame[26], frame[27]

A real Cycle1 frame from 2026-09-10 decodes as outdoor 16 C, evaporator gas
14 C, discharge 34 C, frequency 31 Hz, current 2 A and EVO 12%. This resolves
the v0.5.0 error: frequency/current/EVO existed in the expected protocol; the
old decoder was simply reading the wrong byte positions.

## Service inference

The inference does not invent undocumented enable bits. It uses decoded state plus the IDU water target:

- Cycle 1 enabled: MODE bit 0 (documented).
- Cycle 2 enabled: MODE bit 1 (documented).
- DHW enabled: PARAM 20 bit 7 (documented and observed).
- Pump running: PARAM 21 bit 7 (documented and observed).
- DHW active: hydraulics active + IDU water target matching DHW setpoint; high confidence when C1/C2 are disabled.
- Cycle 1/2 active: hydraulics active + corresponding enable bit + IDU target matching that cycle water setpoint.
- Pool active: POOL is the fourth bit of Remote Command `CYCLE ENABLE` (mask `0x08`). If a physical Remote Command carrying that bit has been observed, it raises inference confidence; otherwise passive inference remains lower confidence because the periodic System Controller pool-enable confirmation field is not yet identified.
- If two setpoints collide, state is reported as `ambiguous` rather than guessed.

Topics:

    hisense_hnet/derived/active_service_candidate
    hisense_hnet/derived/active_service_confidence
    hisense_hnet/derived/active_service_reason
    hisense_hnet/derived/thermal_direction_candidate
    hisense_hnet/derived/dhw_heating_candidate
    hisense_hnet/derived/cycle1_active_candidate
    hisense_hnet/derived/cycle2_active_candidate
    hisense_hnet/derived/pool_active_candidate

## Safe first run

Keep `control.enabled: false`. To monitor continuously without any active bus write:

    python3 hnet2mqtt.py -c config.yml --no-active-probe --no-virtual-remote --dry-run

For the 72-hour measurement, `--dry-run` is fine: it suppresses writes but decoding, MQTT publication and energy persistence continue normally.

To watch the important topics:

    mosquitto_sub -h "$MQTT_BROKER" -p 1883 -v \
      -t 'hisense_hnet/derived/#' \
      -t 'hisense_hnet/energy/#' \
      -t 'hisense_hnet/state/#'

For a Hi-Mit-less setup, `config.himitless.example.yml` is a reference profile. It pins the verified system roles 0x29/0x49, enables firmware-local ACK awareness and enables HA controls. Use it only with bridge firmware that provides the required local ACK behaviour and with the physical Hi-Mit disconnected.

Diagnostic topics include:

    hisense_hnet/diagnostic/firmware_auto_ack
    hisense_hnet/diagnostic/firmware_auto_ack_seen_count
    hisense_hnet/diagnostic/firmware_auto_ack_configured
    hisense_hnet/diagnostic/firmware_auto_ack_conflict
    hisense_hnet/diagnostic/virtual_remote_active
    hisense_hnet/diagnostic/tx_echo_latency_ms
    hisense_hnet/diagnostic/tx_echo_max_latency_ms
    hisense_hnet/diagnostic/tx_echo_slow_count
    hisense_hnet/diagnostic/tx_echo_window_seconds
    hisense_hnet/diagnostic/aux_poll_active
    hisense_hnet/diagnostic/aux_status_seen_count
    hisense_hnet/diagnostic/firmware_auto_ack_aux_configured
    hisense_hnet/diagnostic/firmware_auto_ack_aux_seen_count
    hisense_hnet/telemetry/system/#

With `home_assistant.publish_unobserved_telemetry: false` (the default),
telemetry/energy discovery topics are retained tombstones until their state has
been observed. When the first valid value arrives, discovery is republished and
Home Assistant creates the entity automatically.

At startup, `mqtt.clear_volatile_retained_on_connect: true` removes measurements
left by an older process before availability returns to `online`. Configuration
profiles and persisted cumulative energy remain available. Per-group freshness
topics prevent an hourly IDU sample from being presented as current indefinitely.


## Internal capture (v0.4.5)

Long captures are now written by `hnet2mqtt.py` itself. By default:

    captures/hnet_capture_YYYY-MM-DD.ndjson

The path is relative to `config.yml`, not to the shell's current directory. A new
file is selected automatically at local midnight; restarting the process on the same
day appends to the existing daily file. Each line is one JSON object and can be
parsed independently. Event kinds currently include:

    raw_rx
    mqtt_publish
    mqtt_command
    bus_tx_intent
    session_start
    session_stop

`raw_rx` preserves the original bridge payload plus parsed `frame_hex` and validation
result. `mqtt_publish` records the decoded MQTT publications actually emitted by the
daemon. Home Assistant discovery payloads are excluded by default because they are
large and repetitive.

Capture health is also published on:

    hisense_hnet/diagnostic/capture

It reports the current file, number of events written by the running process, file
size and any write errors. Lines are flushed immediately and `fsync()` is performed
periodically (30 s by default), limiting data loss without forcing a disk sync for
every bus frame.

For a 72-hour run that survives shell logout, use:

    ./run_72h.sh

The helper uses `nohup` and a clean `TERM` timeout. For automatic restart after a
machine reboot, an example user-systemd unit is included under `systemd/`.

To summarize capture files without loading them entirely into RAM:

    python3 capture_report.py captures/hnet_capture_*.ndjson


## Offline self-test

    python3 selftest.py

It does not connect to MQTT and does not write to the H-NET bus.

## Control status

Control remains disabled in the generic example configuration. In v0.4.5, `control.transaction.always_refresh_before_write: true` makes every state-changing command start from a fresh OP61 snapshot. The daemon queues the original HA/MQTT command, requests OP61, waits for the OP61/OP65/OP60 controller chain to become quiet, then sends the locked Remote Command automatically. No second HA click is required.

The transaction remains `lock -> command -> verify target -> unlock -> verify lock release`. If the requested target is not confirmed, the fail-safe unlock is built from the freshest observed state rather than imposing an unconfirmed requested value.

POOL enable encoding is established in the Remote Command: fourth `CYCLE ENABLE` bit, mask `0x08`. Pool ON/OFF control is still not exposed because a confirmed periodic System Controller field for current POOL enable state has not yet been identified. v0.4.1 preserves a last-observed physical Remote Command POOL bit; if that shadow is unknown, every state-changing Remote Command is refused rather than risk clearing POOL.

## Installation-aware Home Assistant discovery (v0.4.2)

The controller stores which services are installed (Cycle 1, Cycle 2, DHW, Pool),
but the exact H-NET installation-configuration bitmap/parameter has **not yet been
identified** in the available captures. v0.4.2 therefore does not guess absence.

`installation.services` accepts `true`, `false`, or `auto`:

- `true` / `false`: authoritative installation configuration.
- `auto`: starts `UNKNOWN`; positive bus evidence can promote it to `PRESENT`.
- inactivity never changes a service to `ABSENT`.

For the current installation Pool is configured `false`, so Pool state, energy and
control entities are removed from Home Assistant MQTT Discovery. Cycle1/Cycle2/DHW
remain `auto` until stronger configuration evidence is decoded. The diagnostic topic
`hisense_hnet/diagnostic/installation` reports state, source and confidence for every
service.

If an explicitly absent service is targeted by MQTT control, the command is rejected.
For Pool specifically, `pool: false` also makes Remote Command generation safe without
waiting for a physical POOL-bit shadow: CYCLE ENABLE bit 4 (`0x08`) is forced to zero.

## Documentation

Detailed protocol history, current mappings, energy/COP rationale, validation method and open reverse-engineering questions are maintained under [`Documentation/`](Documentation/README.md).

Starting with v0.5.5, protocol/behavior changes must update the relevant documentation in the same release; see [`Documentation/MAINTENANCE.md`](Documentation/MAINTENANCE.md).

## Acknowledgements

This project is based on independent reverse-engineering and testing of the
Hisense H-NET / H-Link protocol.

Special thanks to **Alessio Valeri** for making his Hisense H-Link protocol
research and documentation publicly available. His work has been a valuable
external reference for understanding the protocol and for cross-checking
observations made during the development of `hnet2mqtt`.

Special thanks also to **Arnold**, developer and maintainer of the
**P1P2MQTT bridge**, which provides the raw H-NET traffic consumed by
`hnet2mqtt` for decoding, testing and validation.

`hnet2mqtt` is an independent external decoder and does not include the
P1P2MQTT firmware or firmware patches.

Unless explicitly stated otherwise, protocol mappings marked as confirmed,
candidate or experimental in this repository refer to validation work
performed within the `hnet2mqtt` project.
