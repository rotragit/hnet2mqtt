# Migration v0.5.5 -> v0.5.6

v0.5.6 is a decoder/documentation update. It does not require a P1P2MQTT firmware change and does not alter the control transaction path.

Build from the tagged/committed Git tree:

```bash
./tools/build_release.sh HEAD
```

Install the resulting archive on the reference host:

```bash
./tools/install_release.sh dist/hnet2mqtt-v0.5.6.tar.gz
```

The installer preserves the existing `config.yml`, existing energy/controller state, and the new native OP64 state file on later upgrades.

The v0.5.5 configuration remains valid. Optional explicit native-output persistence settings are:

```yaml
energy:
  native_output:
    state_file: ./hnet2mqtt_native_output.json
    persist_state: true
    persist_interval_seconds: 60
```

These are also the runtime defaults, so no configuration edit is required.

## Semantic change

For daily thermal energy, prefer `energy/thermal_output_today_kwh` from native OP64 buckets. The older `thermal_energy_0a_today_candidate_kwh` is retained for comparison and remains explicitly candidate.
