# Changelog

## 0.5.7

- Confirm IDU sparse/full `0x06` as DHW tank temperature and `0x08` as PHEX outlet temperature from synchronized cross-installation observations.
- Expose `0x03` as active/operational water target.
- Confirm AUX OP6C `f[40]` and IDU OP9F `f[20]` as the same coarse WATER FLOW field; rename the engineering conversion to `water_flow_m3h_approx`.
- Withdraw the universal `0x0A * 0.05 kW/raw` instantaneous thermal-power interpretation and all `0x0A`-based daily/COP entities; retain `0x0A` raw.
- Withdraw the former ODU F2 `f[15]/f[23]` IDU-liquid candidate and sparse ODU `0x0F` alias; retain raw bytes.
- Rename the OP64 daily aggregate to `thermal_output_today_from_intervals_kwh` and document per-bucket quantization versus the controller's finer internal day accumulator.
- Keep OP64 as the canonical thermal numerator for candidate COP.
- Add v0.5.7 discovery manifest, cleanup/rollback handling, migration notes and regression tests.

## 0.5.6

- Decode System Controller OP64 native Energy Data Output buckets with controller-local timestamp and confirmed `0.1 kWh/raw` scale.
- Persist OP64 bucket identities/daily totals and deduplicate retransmissions across runtime/restarts.
- Add native thermal Output MQTT/HA entities and OP64-based COP candidate views.
- Keep IDU event `0x0A` as a live thermal-power candidate rather than the authoritative daily thermal-energy source.
- Add OP64 replay tooling, validation evidence, discovery manifest updates and rollback-to-v0.5.5 cleanup support.


## 0.5.5

- Add a consolidated `Documentation/` tree covering project history, current protocol mappings, control/transport safety, telemetry/events, energy/COP, monobloc profiles, reverse-engineering method, open questions, release traceability and validation artifacts. Documentation updates are now part of the release checklist.
- Decode sparse IDU/ODU parameter-value events; promote live IDU gas/liquid/inlet/outlet temperatures and ODU compressor-frequency event `0x11`.
- Add `0x0A` native thermal-output candidate with configurable scale; reference-day integration at `0.05 kW/raw` matched the wired-controller Output Total(Day) within about 1%.
- Correct AUX water-flow semantics: publish raw byte plus candidate m3/h conversion; withdraw the incorrect direct-L/min entity.
- Add monobloc model profiles and configurable residual electrical estimation (standby, circulation state, outdoor-fan fallback).
- Add candidate daily OP94/thermal/residual electrical totals and corrected COP.
- Add v0.5.5 discovery manifest, retained cleanup and rollback-to-v0.5.4 support.


## 0.5.4

- Decodes the four-byte packed controller date/time carried by native IDU OP93 and repeated by ODU OP94; publishes the controller-local datetime without inventing a timezone.
- Binds each paired OP94 electrical-energy bucket to its decoded controller datetime while retaining the conservative candidate Wh/W naming.
- Decodes controlled Favourite-menu OP90 traffic: Quiet Mode (`frame[10]=0x07`) and Night Mode (`frame[9]=0x4B`), with all-zero OP90 observed for OFF.
- Corrects the 2026-09-18 experimental interpretation of System parameter 22 bit `0x08`: controlled testing proves it is **Auto Heat**, not DHW Boost. Auto Heat is read-only and activates the write-preservation guard while ON.
- Surfaces Cycle 1/2 Water ECO, Auto Heat, Quiet Mode and Night Mode as Home Assistant binary sensors.
- Adds a non-consuming self-origin TX ledger. ACK or retransmission of a frame emitted by hnet2mqtt is never accepted as machine-state confirmation or physical-remote evidence merely because the short one-shot echo entry has already been consumed/expired.
- Makes the transaction invariant explicit and regression-tested: **command intent != ACK != confirmed state**. Only authoritative controller status/update feedback can confirm a requested state; timeout unlock is built from the freshest observed state.
- Documents that Holiday and panel Locking produced no dedicated H-NET frames in controlled Favourite tests; DHW Boost likewise produced no immediate dedicated frame and remains pending a test during active DHW production.
- Removes the local experimental DHW-Boost candidate patch from the release tree; no speculative DHW Boost write is shipped.
- Adds v0.5.4 discovery/retained-state cleanup and rollback-to-v0.5.3 support.

## 0.5.3

- Retains OP61 System parameters 23..37 as raw MQTT/state evidence instead of silently discarding them.
- Preserves arbitrary unknown OP63 parameter IDs as `param_<id>_raw` and logs ID/old/new transitions.
- Adds read-only Cycle 1/2 Water ECO decoding from CYCLE MODE bits 0/1.
- Adds a default-on preservation guard for non-zero unmapped System parameters and room ECO state before normal Remote Command writes.
- Keeps unknown OP63 IDs above 37 non-retained while preserving them in live MQTT/state JSON and NDJSON capture.
- Adds rollback cleanup for v0.5.3-only retained raw/diagnostic state.
- No firmware, OP93/OP94, ACK timing or validated command-frame changes.

## 0.5.2

- Tracks every native OP93 request and OP94 response, with pairing, response latency and missing/unpaired response counters.
- Uses paired OP93-to-OP93 timing as the only candidate power basis; OP94-to-OP94 gaps are never stretched across a lost response.
- Force-publishes every OP94 bucket, including repeated values and zero.
- Adds explicitly-candidate `electrical_energy_interval_candidate_wh`, `electrical_power_avg_candidate_w` and validity telemetry; preserves neutral `op94_value_raw`.
- Removes v0.5.1 AUX raw compatibility aliases in favor of canonical `water_flow_l_min` and `wp1_pwm_command_percent`.
- Adds release-manifest-based MQTT retained garbage collection, cumulative legacy cleanup and retained backup during installation.
- Stops recreating disabled experimental thermal retained state at startup.
- No firmware, ACK, control-frame or lock/unlock changes.

## 0.5.1

- Corrects ODU OPF2 28-byte/36-byte offsets using Alessio Valeri's published H-NET layout; canonical telemetry now exposes outdoor/evaporator/discharge temperatures, compressor frequency, compressor current and EVO %.
- Keeps only Alessio's explicitly uncertain IDU-liquid-temperature label as a candidate.
- Publishes AUX OP6C WATER FLOW as canonical `water_flow_l_min` and keeps `water_flow_raw` as a compatibility alias.
- Publishes AUX OP6C WATER PUMP SPEED as `wp1_pwm_command_percent`; Hisense EC WP1 semantics explain 5 as the high/max-speed end of the PWM command range and 100 as standby.
- Renames neutral OP94 bytes 15..16 to `op94_value_raw`; withdraws the v0.5.0 raw==Wh and derived-average-kW publications. The ~300 s OP93/OP94 interval is reporting cadence only.
- Documents Hisense native Energy Configuration: capacity and electrical consumption can be estimated internally without an external power meter, making native capacity/power/COP mapping the preferred future path.
- Prevents OP94 from refreshing ordinary ODU F2 telemetry freshness.
- Disables the local thermal kWh integrator by default because decoded IDU inlet/outlet temperatures are only about hourly on the reference unit; pre-0.5.1 thermal totals are not imported into the v2 state.
- Refreshes System telemetry age on OP61/OP63, not only OP60/OP65.
- Prevents stale IDU temperatures from driving HEATING/COOLING direction inference.
- Uses new Home Assistant object IDs for corrected ODU fields and tombstones misleading v0.5.0 candidate/history entities.
- Marks Home Assistant diagnostic entities disabled by default.
- No firmware or control-transaction changes.

## 0.5.0

- Adds passive decoding of the periodic IDU `OP93` -> ODU `OP94` exchange.
- Exposes `OP94` bytes 15..16 as `op94_interval_raw` and preserves the complete
  payload for future reverse engineering.
- Adds candidate electrical input energy for the preceding roughly five-minute
  interval and candidate average electrical power. The `raw == Wh` interpretation
  remains explicitly candidate until externally metered on additional systems.
- Publishes OP94 cadence/freshness diagnostics and gives the new Home Assistant
  electrical entities independent freshness availability.
- Adds configuration for nominal OP94 cadence, tolerance and freshness.
- Documents the corrected ACK timing: physical Hi-Mit representative ACKs around
  2 ms (historical AUX median 3.538 ms), working firmware System ACK around 4-5 ms.
- Adds a clean unified P1P2MQTT firmware patch: H_SERIES `ERROR_BE` read-back
  workaround, `RB_SIZE` 65 -> 81 and early System/AUX local ACK.
- Updates the firmware installer to apply all three known-good H-NET changes.
- Clarifies that H-NET frames expose a source address, not a proven destination
  byte, and that the virtual device impersonates the Hi-Mit role rather than the IDU.

## 0.4.8

- Clears volatile retained observations on the first MQTT connection of each process.
- Adds per-source telemetry age/freshness diagnostics and Home Assistant availability.
- Adds Discovery for IDU inlet/outlet and other useful IDU/energy measurements.
- Leaves low-confidence raw fields available on MQTT/JSON without exposing each as an HA entity.
- Fixes AUX polling after a completed control transaction.
- Invalidates delta-T/power when flow is zero, invalid or stale and prevents such samples from entering energy integration.
- Adds regression tests for retained cleanup, freshness, zero-flow energy and post-transaction AUX polling.

## 0.4.7

- Adds virtual AUX polling from role `0x2F` using the exact captured OP6C request.
- Extends `HNET_MONITORACK` with a firmware-local `2F 06` ACK for `0x79` data frames.
- Adds role-aware classification and counters for firmware-local System/AUX ACKs.
- Treats external `0x2F` requests as physical Hi-Mit presence and inhibits takeover.
- Refuses AUX polling unless firmware AUX auto-ACK is explicitly configured.
- Makes Home Assistant telemetry and energy Discovery observation-driven by default.
- Adds regression coverage for AUX request bytes, ACK classification, echo suppression,
  physical-AUX conflict detection and delayed telemetry Discovery.

## 0.4.6

- Fixes false physical Hi-Mit detection when P1P2MQTT/MQTT delivers a local TX echo more than three seconds late.
- Makes the TX-echo recognition window configurable (`virtual_remote.tx_echo_timeout_seconds`, default 15 seconds).
- Adds configurable slow-echo classification (`tx_echo_slow_threshold_seconds`, default 3 seconds).
- Adds MQTT/Home Assistant diagnostics for last/max echo latency and slow-echo count.
- Changes `firmware_auto_ack_conflict` from a permanent latch to the current live conflict state; it returns to OFF after the physical-remote timeout.
- Adds an offline regression test for the 5.816-second echo delay observed on 2026-08-24.

## 0.4.5

- Decodes System Controller OP60 as installation topology/configuration.
- Uses differential-tested OP60 bits for Cycle2, DHW and Pool presence/absence; Cycle1 bit 0x40 remains positive-only high-confidence evidence.
- Decodes OP65 controller limits, with documented HEAT C1/C2 limits separated from candidate adjacent fields.
- Persists the latest valid OP60/OP65 frames to a local controller-profile cache and reloads them after daemon restart.
- Home Assistant discovery now removes services learned absent from OP60 and can use high-confidence learned HEAT limits for C1/C2 controls.
- Adds controller configuration/limits diagnostic MQTT entities.
- Keeps complete raw OP60/OP65 payloads alongside semantic decoding.

## 0.4.4

- Added validated Hi-Mit-less transport support using an ATmega/P1P2Monitor `HNET_MONITORACK` hook.
- Firmware-local 0x29 ACKs are distinguished from physical Hi-Mit traffic, so they do not inhibit virtual takeover.
- Suppresses MQTT/Python ACKs when `virtual_remote.firmware_auto_ack: true`, preventing double ACKs.
- Added low-claim raw publication of System Controller OP60/OP65 supplemental replies.
- Added queued pre-write refresh: one HA/MQTT command now requests a fresh OP61, waits for the controller reply chain to settle, then resumes the safe transaction automatically.
- Added HA diagnostics for firmware auto-ACK and virtual Hi-Mit state.
- Added `config.himitless.example.yml` for the validated 0x29/0x49 installation.
- Offline self-test now covers OP60/OP65, firmware ACK classification/no-double-ACK, and queued fresh-status control.

## 0.4.3

- Added internal append-only NDJSON capture with automatic daily rotation.
- Captures raw bridge RX payloads, parsed frame hex/validity, decoded MQTT publications, incoming MQTT commands, and bus TX intents.
- Added `hisense_hnet/diagnostic/capture` with current path, file size, event count and write errors.
- Capture files are flushed line-by-line and periodically `fsync()`ed for long unattended runs.
- Added `run_72h.sh` / `stop_72h.sh`, `capture_report.py`, and an example user-systemd unit.
- Fixed dry-run TX echo tracking: a frame suppressed by `--dry-run` no longer creates an expected TX echo.

## 0.4.2

- Added installation service profile (`cycle1`, `cycle2`, `dhw`, `pool`) with tri-state `auto/true/false`.
- `auto` is conservative: positive evidence can prove presence; inactivity never proves absence.
- Home Assistant MQTT Discovery is installation-aware and publishes retained tombstones for explicitly absent services.
- Current installation defaults Pool to absent (`pool: false`), so Pool entities are removed.
- Commands targeting explicitly absent services are rejected.
- Remote Command generation forces POOL bit `0x08` off when Pool is explicitly absent; otherwise the previous fail-safe shadow-preservation rule remains.
- Added `hisense_hnet/diagnostic/installation` and per-service installation topics.
- Kept the controller installation bitmap marked as not-yet-identified rather than guessing a protocol field.


## 0.4.1
- Corrected POOL enable mapping: fourth bit of Remote Command CYCLE ENABLE, mask `0x08`.
- Preserves the last observed physical Remote Command POOL bit in every generated command.
- Fail-safe: if POOL enable shadow is unknown, state-changing Remote Commands are refused rather than silently clearing POOL.
- Pool service inference gains confidence when the observed POOL bit is set; periodic System Controller POOL enable mapping remains unresolved.


## 0.4.0

- Added persistent candidate thermal power/energy integration from IDU flow + delta-T.
- Added per-day/per-service thermal energy buckets: DHW, Cycle1, Cycle2, Pool, Unknown.
- Added active-service inference with confidence/reason and ambiguity handling.
- Added `dhw_heating_candidate`, `cycle1_active_candidate`, `cycle2_active_candidate`, `pool_active_candidate`.
- Added `dhw_target_reached_candidate` alias for observed PARAM 8 behavior.
- Added `cycle_mode_pump_enable_candidate`; removed any assumption that `cycle_mode_raw=16` means DHW heating.
- Renamed ODU frequency/current/EVO outputs to explicit candidate names and exposed subtype/raw positions.
- Added raw ODU-controller 0xF3 C0/C1 decoding.
- Added startup `syncing` availability until fresh OP61 status arrives.
- Added RLock serialization between MQTT callback and main tick loop.
- Added pre-write full-status freshness limit.
- Controls remain disabled by default; Pool ON/OFF remains intentionally unsupported.
