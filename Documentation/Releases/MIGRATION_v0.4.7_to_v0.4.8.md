# Migration v0.4.7 -> v0.4.8

No firmware change is required. Keep the v0.4.7 ATmega `HNET_MONITORACK` firmware
already installed; v0.4.8 changes only the Python service and MQTT Discovery.

1. Stop v0.4.7.
2. Copy `hnet2mqtt_energy.json` and `hnet2mqtt_controller_profile.json` from the
   v0.4.7 directory into the new v0.4.8 directory.
3. Preserve installation-specific MQTT credentials and settings in `config.yml`.
4. Run `python3 selftest.py` and require the v0.4.8 PASS result.
5. Install the supplied systemd unit, reload systemd and restart the service.

On its first broker connection the service intentionally deletes volatile
retained observations under `hisense_hnet/state`, `telemetry`, `derived` and the
instantaneous energy topics. Fresh values are recreated from bus traffic;
persisted cumulative energy and OP60/OP65 configuration are restored from disk.

The old `HI-THERMA/#` namespace and its old Home Assistant Discovery configs are
outside hnet2mqtt's namespace and are not removed automatically. If still present,
remove their retained messages separately as already identified in the MQTT audit.
