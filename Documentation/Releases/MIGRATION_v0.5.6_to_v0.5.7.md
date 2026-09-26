# Migration v0.5.6 -> v0.5.7

No firmware or H-NET control-frame change is required.

## MQTT/Home Assistant semantic changes

Renamed/new:

- `telemetry/aux/water_flow_m3h_approx`
- `telemetry/idu/water_flow_m3h_approx`
- `telemetry/idu/dhw_temperature`
- `telemetry/idu/phex_out_temperature`
- `telemetry/idu/active_water_target`
- `energy/thermal_output_today_from_intervals_kwh`

Withdrawn/tombstoned:

- `telemetry/aux/water_flow_m3h_candidate`
- `telemetry/idu/water_out_temperature` (sparse-event semantic)
- `telemetry/idu/thermal_power_0a_candidate_kw`
- `telemetry/odu/odu_event_idu_liquid_temperature_candidate`
- `energy/thermal_power_0a_candidate_kw`
- `energy/thermal_energy_0a_today_candidate_kwh`
- `energy/cop_op94_candidate`
- `energy/cop_corrected_candidate`
- `energy/thermal_output_today_kwh`
- ODU `idu_liquid_temperature_candidate` discovery entity

The raw fields remain available where useful for reverse engineering.

Run the normal retained-state cleanup after upgrading so old retained values do not coexist with the corrected names.
