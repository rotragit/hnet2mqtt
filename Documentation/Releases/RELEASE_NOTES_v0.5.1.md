# hnet2mqtt v0.5.1 release notes

## Baseline

Built directly from the supplied `hnet2mqtt_v0_5_0` source archive. Control
framing, transactional lock/unlock behavior and the bundled Hisense firmware
patch are unchanged.

Supplied v0.5.0 source archive SHA-256:

    a0548dea798e179788757673c169dbc568d7c91c0e46b74c42a78ffb323d2524

## Protocol corrections

Source provenance and section references are recorded in `SOURCES_v0.5.1.md`.

- ODU OPF2 now follows Alessio Valeri's published 28-byte and 36-byte layouts.
  Correct canonical fields are outdoor temperature, evaporator-gas temperature,
  discharge temperature, compressor frequency, compressor current and EVO %.
  The IDU-liquid-temperature field remains candidate because Alessio explicitly
  marks that label uncertain.
- AUX OP6C byte 40 is published as `water_flow_l_min`; byte 38 is published as
  `wp1_pwm_command_percent`. Legacy raw aliases remain in MQTT/JSON.
- Hisense's EC WP1 semantics are documented correctly: `<5` means maximum speed,
  5-60 is the command range from maximum toward minimum speed, and 100 is
  standby. The number is not literal pump-speed percent.
- OP94 bytes 15..16 are renamed from `op94_interval_raw` to neutral
  `op94_value_raw`. The OP93/OP94 exchange occurs about every 300 s, but that is
  reporting cadence only; physical quantity, scale and accumulation window are
  not established.
- v0.5.0 OP94 candidate Wh/kW topics remain withdrawn. Hisense documentation
  confirms that the machine can internally estimate capacity and electrical
  consumption without an external power meter, so future work will search for
  the native estimated capacity/power/COP fields rather than infer OP94 units.

## Home Assistant migration

New canonical entities use new object IDs so history from the old wrong ODU
offsets is not reused. Discovery tombstones the v0.5.0 ODU temperature,
frequency/current/EVO candidate entities, old OP94 interval raw entity, old
OP94 Wh/kW entities, and the old `Water flow candidate` entity.

## Thermal metering

The local flow x delta-T thermal integrator remains experimental and disabled by
default. Full IDU inlet/outlet telemetry is about hourly on the reference unit,
which is not suitable for continuous thermal-energy integration. Old semantic
thermal state is not imported.

## Firmware and control

No firmware change. No change to the validated System/AUX local ACK path, Hi-Mit
virtualization, address learning, control frames, lock/unlock sequencing or
transaction recovery.

## Validation

`selftest.py` includes regression tests using the real 2026-09-10 Cycle1 ODU
frame (`31 Hz`, `2 A`, `EVO 12`) and AUX flow/PWM frame (`14 L/min`, PWM command
`5`). Replay of the Cycle1 capture parses 354/354 H-NET frames as valid and the
AUX sequence checker finds 40/40 complete AUX transactions.
