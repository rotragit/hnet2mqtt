# hnet2mqtt v0.5.7 release notes

v0.5.7 is a protocol-semantics correction release built on v0.5.6. It does not change the control transaction path or require a P1P2MQTT firmware change.

## Confirmed telemetry

- IDU parameter `0x06`: DHW tank temperature.
- IDU parameter `0x08`: PHEX outlet temperature.
- IDU parameter `0x09`: water inlet temperature.
- IDU parameter `0x03`: active/operational water target (not necessarily the stored user setpoint).
- AUX OP6C `f[40]` and IDU OP9F `f[20]`: same coarse WATER FLOW quantity.

The water-flow wire byte remains canonical. `raw * 0.1 m3/h` is exposed as an approximate/quantized engineering value, not as the controller's high-resolution flow measurement.

## Withdrawn interpretations

- `IDU 0x0A * 0.05 kW/raw` is no longer exposed as instantaneous thermal power. The raw byte is retained for reverse engineering.
- The historical ODU F2 `f[15]/f[23] = IDU liquid temperature` candidate is withdrawn. The byte remains raw.
- Sparse ODU parameter `0x0F` is retained raw rather than inheriting the withdrawn F2 label.

## Native thermal energy

OP64 `frame[16] * 0.1 kWh` remains the confirmed native thermal Output bucket. v0.5.7 renames the daily sum to `thermal_output_today_from_intervals_kwh` to make clear that the value is reconstructed by summing quantized interval buckets.

Multi-day validation showed exact agreement with the controller on several complete days, while 2026-09-23 produced 42.0 kWh from OP64 intervals versus 41.7 kWh in the controller history. No duplicate, missing bucket, or protocol anomaly explained the 0.3 kWh difference. The decoder therefore treats this as expected quantization behavior rather than claiming the bucket sum is the controller's internal daily accumulator.

Candidate COP views use OP64 thermal energy as numerator. Historical `0x0A`-based COP entities are removed/tombstoned.
