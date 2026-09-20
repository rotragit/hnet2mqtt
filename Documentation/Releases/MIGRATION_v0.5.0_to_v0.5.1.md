# Migration v0.5.0 -> v0.5.1

v0.5.1 keeps the validated firmware and control path unchanged. The migration
corrects telemetry semantics and intentionally replaces some Home Assistant
entity IDs.

## Important changes

1. ODU F2 offsets are corrected from Alessio Valeri's published mapping. Use:
   `outdoor_temperature`, `evap_gas_temperature`, `discharge_temperature`,
   `compressor_frequency_hz`, `compressor_current_a`, `evo_percent`. Old
   candidate entities are tombstoned.
2. AUX byte 40 is canonical `water_flow_l_min`. AUX byte 38 is canonical
   `wp1_pwm_command_percent`; remember 100 means standby, not 100% speed. Raw
   aliases remain for compatibility.
3. OP94 is `op94_value_raw`. The old `op94_interval_raw`, candidate Wh/kW and
   power-basis entities are tombstoned. Roughly 300 s is the native report
   cadence, not a proven energy window.
4. The old `energy/flow_candidate_l_min` Home Assistant entity is withdrawn in
   favor of `telemetry/aux/water_flow_l_min`.
5. Experimental local thermal power/energy integration remains disabled unless:

       energy:
         thermal_metering_enabled: true

   Do not use it as the normal energy source on the reference installation: the
   decoded IDU inlet/outlet temperature pair is only about hourly.
6. v0.5.1 does not import the old version-1 thermal cumulative state.

## Recommended upgrade

Run `install_v0.5.1.sh` from the release directory. It backs up the current
systemd unit/configuration, preserves the controller-profile cache, creates a new
venv, runs the offline self-test before touching the live service, switches the
system service to `~/hnet2mqtt_v0_5_1`, then verifies that it is
active.

The old `~/hnet2mqtt_v0_5_0` tree is not modified. Roll back with
`rollback_v0.5.1.sh`.
