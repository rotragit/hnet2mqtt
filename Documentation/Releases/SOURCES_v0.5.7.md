# Sources and evidence used for v0.5.7

## Primary evidence

The semantic changes are based on synchronized H-NET 1/2 captures and wired-controller observations from two installations:

- Romano: Hisense Hi-Therma monobloc AHZ-044HCDS1.
- Rafał: split AHM-080HCDSAA + AHW-080HCDS1.

The cross-installation comparison confirmed IDU parameters 0x05/0x06/0x07/0x08/0x09, active target behavior for 0x03, the shared coarse flow value in AUX OP6C f[40] and IDU OP9F f[20], and disproved the former ODU F2 IDU-liquid candidate.

## OP64 multi-day evidence

OP64 was observed at about 30-minute cadence with `frame[16]` scaled by 0.1 kWh. Complete controller days reproduced the displayed Output(Day) exactly on multiple dates. On 2026-09-23, 48 distinct timestamped buckets summed to 42.0 kWh while the controller history showed 41.7 kWh. Both 0.3-kWh buckets were associated with plausible compressor/circulation starts; neither was a duplicate or malformed transaction. This supports interval quantization as the remaining explanation and motivates the explicit `today_from_intervals` naming.

## Historical evidence retained but no longer promoted

The 2026-09-19 monobloc capture showed a close daily correlation when integrating `0x0A * 0.05 kW`. Later synchronized DHW observations showed hydraulic output changing substantially while 0x0A remained in a narrow range, so the universal instantaneous-power interpretation is withdrawn rather than deleted from the project history.
