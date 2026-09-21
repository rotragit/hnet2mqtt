# hnet2mqtt v0.5.6 release notes

v0.5.6 adds the native thermal-energy path used by the wired controller's `Energy Data -> Output` display.

## Native OP64 Output energy

System Controller OP64 frames are decoded as approximately 30-minute thermal Output buckets. The four bytes at `frame[8:12]` use the already-validated packed controller-local date/time format, and controlled 2026-09-21 evidence establishes:

```text
thermal_output_interval_raw = frame[16]
thermal_output_interval_kwh = frame[16] * 0.1
```

Bucket identity is persisted by controller timestamp plus raw value, preventing duplicate/retransmitted frames and daemon restarts from double-counting daily Output.

## Controlled validation

On 2026-09-21 the OP64 buckets before an isolated DHW run summed to 14.4 kWh, exactly matching the wired-controller pre-test Output(Day). The DHW run then closed two non-zero OP64 buckets, raw 27 and 33, i.e. 2.7 + 3.3 = 6.0 kWh. The resulting native daily total was 20.4 kWh, exactly matching the wired controller after the final bucket closed.

The 17.1 -> 20.4 kWh panel jump observed just after shutdown is therefore explained by closure of the second 3.3 kWh half-hour bucket.

## Energy/COP semantics

- OP64 is now the preferred native daily thermal-energy source on the reference installation.
- IDU event `0x0A * 0.05 kW/raw` remains a live thermal-power candidate and is no longer required for daily thermal-energy reconstruction.
- Existing OP94/residual electrical estimates remain candidates.
- New COP views use OP64 thermal Output as numerator with OP94-only or corrected electrical candidate denominators.

## MQTT / Home Assistant

New energy topics include:

```text
hisense_hnet/energy/thermal_output_interval_raw
hisense_hnet/energy/thermal_output_interval_kwh
hisense_hnet/energy/thermal_output_bucket_datetime
hisense_hnet/energy/thermal_output_today_kwh
hisense_hnet/energy/thermal_output_native_json
hisense_hnet/energy/cop_native_op94_candidate
hisense_hnet/energy/cop_native_corrected_candidate
```

## Upgrade and safety

No firmware or control-write change is introduced. Build the exact Git release with `tools/build_release.sh` and install it with `tools/install_release.sh`. The generic installer now preserves `hnet2mqtt_native_output.json` in addition to the existing runtime state files.
