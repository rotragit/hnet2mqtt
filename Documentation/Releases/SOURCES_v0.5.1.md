# hnet2mqtt v0.5.1 source traceability

This release distinguishes three evidence classes:

1. **Protocol mappings published by Alessio Valeri** are treated as authoritative
   for the Hisense Hi-Therma H-NET platform used by this project.
2. **Hisense service-handbook semantics** are authoritative for machine operation,
   controls, limits and diagnostic meanings.
3. Fields still marked unknown/questioned in the public protocol notes, plus local
   correlations that do not yet have an explicit mapping, remain raw/candidate.

## Alessio Valeri H-NET protocol

- Repository: <https://github.com/alex89rm/Hisense-H-NET-Protocol>
- Message map used by this release:
  <https://github.com/alex89rm/Hisense-H-NET-Protocol/blob/main/docs/Remote_controller_interface.md>
- HBS Bridge diagnostic surface:
  <https://hbscontroller.alessiovaleri.it/>

Mappings used directly in v0.5.1 include:

- AUX/ADDRESS 242 OP6C: WATER PUMP SPEED at frame byte 38 and WATER FLOW at
  frame byte 40; UNKNOWN1/2/3 stay unknown.
- ODU/ADDRESS 35 OPF2: outdoor temperature, evaporator gas temperature,
  discharge temperature, compressor frequency, compressor current and EVO %
  using the published 28-byte/36-byte layouts. The struck/questioned IDU liquid
  temperature label remains candidate.
- OP93/OP94 exchange is native IDU/ODU traffic. The public table does not assign
  a physical unit to the OP94 bytes retained by hnet2mqtt as `op94_value_raw`.

## Hisense Technical, Installation and Service Handbook

Relevant sections in `T_Hisense-Hi-Therma-Technical catalog.pdf`:

- **10.1.2.1 - 3WVs operation**: 3WV DHW is OFF for space heating and ON for
  DHW operation.
- **10.8.3 - EC WP1 speed control**: PWM input `n-P`; below 5% means maximum
  pump speed, 5-60% commands decreasing speed, 100% means standby.
- **10.8.4 - EC WP1 Water flow feedback**: pump feedback supplies water-flow
  information and defines the iPWM diagnostic ranges.
- **8.3.9.2.3 - Minimum required water flow**: AHZ-044 minimum 8.3 L/min;
  AHZ-080 minimum 10.0 L/min.
- **10.9.4 - Energy configuration**: with `Capcon` enabled, capacity is estimated
  from inlet/outlet water temperature, water-flow feedback and heater outputs.
  Electrical consumption can be measured by optional external meter(s), or when
  `Power_meter_s` is disabled it is estimated from outdoor-unit inverter feedback
  plus heater outputs. Hisense explicitly notes that estimated consumption may
  differ from actual consumption.
- **Troubleshooting alarms 75/78**: WP1 iPWM malfunction and hydraulic-flow
  abnormality semantics.

## Release policy derived from these sources

- `water_flow_l_min` is the canonical AUX water-flow publication; the old raw
  topic is retained only as a compatibility alias.
- `wp1_pwm_command_percent` is a command/PWM value, not literal pump-speed %.
- Correct ODU current/frequency/EVO fields replace the v0.5.0 wrong-offset
  candidates.
- OP94 stays raw. Its roughly 300-second recurrence is report cadence only; it is
  not treated as a five-minute energy bucket and no Wh/W/kW unit is assigned.
- The local thermal-energy integrator is disabled by default because the decoded
  IDU inlet/outlet temperature pair is too sparse for credible continuous
  integration. The preferred next reverse-engineering target is Hisense's native
  capacity / electrical-consumption / COP telemetry.
