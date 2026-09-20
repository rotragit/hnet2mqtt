# Migration v0.5.2 -> v0.5.3

Run the installer from the extracted v0.5.3 release directory:

    ./install_v0.5.3.sh

The installer expects the current tree at `~/hnet2mqtt_v0_5_2` and
installs to `~/hnet2mqtt_v0_5_3`.

It preserves the live `config.yml`, controller profile, optional thermal state
and captures. It creates/reuses a dedicated v0.5.3 virtual environment, installs
requirements, and runs the offline self-test before stopping v0.5.2.

No configuration edit is required. The new safety key defaults to enabled even
when absent from the preserved v0.5.2 configuration:

    control:
      block_on_unmapped_state: true

New observational MQTT state includes:

    hisense_hnet/state/param_23_raw
    ...
    hisense_hnet/state/param_37_raw
    hisense_hnet/state/cycle1_water_eco_enabled
    hisense_hnet/state/cycle2_water_eco_enabled

Unknown OP63 IDs above 37 are published as `state/param_<id>_raw` without retain
and remain available in the internal NDJSON capture.

New safety diagnostics:

    hisense_hnet/diagnostic/control_preservation_guard_active
    hisense_hnet/diagnostic/control_preservation_guard_detail

The guard blocks normal state-changing writes when v0.5.3 observes a non-zero
unmapped System parameter (ID >=23) or non-zero room ECO byte. It does not alter
the transaction fail-safe unlock path.

Rollback:

    ./rollback_v0.5.3.sh

Rollback removes v0.5.3-only retained raw/diagnostic state and restores the
v0.5.2 systemd unit.
