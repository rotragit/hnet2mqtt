# Migration v0.4.5 -> v0.4.6

1. Install v0.4.6 in `~/hnet2mqtt_v0_4_6`; do not overwrite the running v0.4.5 directory.
2. Keep the supplied `config.yml`, which preserves the validated installation settings and adds the 15-second TX-echo window.
3. The supplied `hnet2mqtt_controller_profile.json` already contains the current OP60/OP65 profile.
4. Copy `hnet2mqtt_energy.json` from the running v0.4.5 directory immediately before the final service switch if accumulated candidate energy must be preserved.
5. Create `.venv` and install `requirements.txt`.
6. Run `python3 selftest.py`; it must report the delayed-echo and live-conflict regression tests as OK.
7. Replace `/etc/systemd/system/hnet2mqtt.service` with the supplied unit, run `systemctl daemon-reload`, and restart the service.
8. Verify these retained MQTT topics:
   - `hisense_hnet/diagnostic/firmware_auto_ack_conflict` = `OFF`;
   - `hisense_hnet/diagnostic/physical_himit_present` = `OFF`;
   - `hisense_hnet/diagnostic/virtual_remote_active` = `ON`;
   - `hisense_hnet/diagnostic/tx_echo_window_seconds` = `15.0`.

The protocol mappings, Remote Command layout, OP60/OP65 cache and transaction
sequence are unchanged from v0.4.5. This release changes only TX-echo/conflict
handling and its diagnostics.
