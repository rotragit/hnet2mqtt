# Migration v0.4.8 -> v0.5.0

v0.5.0 is intentionally conservative: existing control/state topics remain
compatible. The main runtime addition is passive OP93/OP94 decoding and candidate
electrical interval telemetry.

## Application update

1. Stop the existing `hnet2mqtt` service.
2. Back up the current directory, `config.yml`, controller profile and energy
   state file.
3. Install the v0.5.0 files and keep your existing installation-specific
   addresses/control settings.
4. Add the following optional energy keys (the shown values are defaults):

       op94_nominal_interval_seconds: 300
       op94_interval_tolerance_seconds: 90
       op94_freshness_seconds: 420

5. Run `python3 selftest.py` and require the v0.5.0 PASS result.
6. Start the service and watch `hisense_hnet/diagnostic/op94_*` plus
   `hisense_hnet/energy/electrical_*`. The first OP94 may take about five minutes.

## Firmware

For Hi-Mit-less operation, v0.5.0 ships the consolidated patch:

    firmware/P1P2MQTT_HNET_UNIFIED_v050.patch

Against the reference P1P2MQTT commit `2b0f077`, it combines the known-good
H_SERIES changes: `ERROR_BE` read-back workaround, `RB_SIZE=81`, and early
System/AUX local ACK.

Run `git apply --check` before applying it. The helper
`firmware/apply_hnet_monitorack.py` can also recognize/apply the three source
changes and is idempotent on the supported layout.

The physical Hi-Mit should remain disconnected while the virtual remote owns
the same ACK roles unless coexistence has been explicitly validated.

## Candidate status of OP94

The OP94 mapping is deliberately not promoted to verified protocol semantics.
The `00 XX`/16-bit field has excellent correlation and transient behavior for a
five-minute electrical-energy bucket, but external meter comparison is still
required. Keep the `candidate` names when exporting or graphing the values.
