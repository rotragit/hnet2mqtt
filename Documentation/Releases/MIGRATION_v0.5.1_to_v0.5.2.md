# Migration v0.5.1 -> v0.5.2

Run the installer from the extracted v0.5.2 release directory:

    ./install_v0.5.2.sh

The installer expects the current tree at `~/hnet2mqtt_v0_5_1` and
installs to `~/hnet2mqtt_v0_5_2`.

It preserves the live `config.yml`, controller profile, thermal state (if any)
and existing captures. Before switching the systemd unit it runs the offline
self-test. After stopping v0.5.1 it executes selective MQTT retained garbage
collection and stores a JSON backup of every tombstoned retained topic in the
versioned backup directory.

No configuration edit is required. `energy.op94_response_timeout_seconds`
defaults to 2.0 seconds if absent from the preserved v0.5.1 configuration.

Removed AUX aliases:

    hisense_hnet/telemetry/aux/water_flow_raw
    hisense_hnet/telemetry/aux/water_pump_speed_raw

New OP94 candidate topics:

    hisense_hnet/energy/electrical_energy_interval_candidate_wh
    hisense_hnet/energy/electrical_power_avg_candidate_w
    hisense_hnet/energy/op94_candidate_valid

New pairing diagnostics include OP93 count/interval, OP94 response latency,
paired/missing/unpaired counts and bucket-basis validity.

Rollback:

    ./rollback_v0.5.2.sh

Rollback first removes v0.5.2-only retained discovery/state, then restores the
v0.5.1 systemd unit.
