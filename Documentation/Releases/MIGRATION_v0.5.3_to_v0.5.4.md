# Migration v0.5.3 -> v0.5.4

Run the installer from the extracted v0.5.4 release directory:

    ./install_v0.5.4.sh

The installer expects the current tree at `~/hnet2mqtt_v0_5_3` and installs to `~/hnet2mqtt_v0_5_4`. It preserves the current `config.yml`, controller-profile cache, energy state and captures, creates a backup of the active systemd unit, runs the offline self-test before stopping the service, applies conservative MQTT retained/discovery cleanup, then starts v0.5.4.

No configuration change is required. The new option defaults to:

    virtual_remote:
      self_origin_window_seconds: 60.0

The existing v0.5.3 configuration can therefore be copied unchanged.

## Home Assistant

v0.5.4 adds observational binary sensors for Cycle 1/2 Water ECO, Auto Heat, Quiet Mode and Night Mode, plus controller-clock/self-origin diagnostics. Quiet/Night state is event-driven and intentionally appears unknown after restart until a new OP90 frame is observed.

## Control behavior

Auto Heat is read-only. While it is ON, the preservation guard blocks normal state-changing Remote Command writes because the safe write representation is not yet known. Manual/fail-safe lock release behavior remains available.

Transport ACK is not considered state confirmation. Existing commands still use fresh status -> locked command -> controller feedback verification -> unlock.

## Rollback

    ./rollback_v0.5.4.sh

Rollback restores the v0.5.3 systemd unit and removes only v0.5.4-only discovery/retained observational state.
