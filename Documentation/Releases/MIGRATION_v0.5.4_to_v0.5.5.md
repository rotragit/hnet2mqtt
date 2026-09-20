# Migration v0.5.4 -> v0.5.5

Run from the extracted release directory:

    ./install_v0.5.5.sh

The installer expects `~/hnet2mqtt_v0_5_4`, installs to `~/hnet2mqtt_v0_5_5`, preserves `config.yml`, controller-profile cache, thermal state and captures, runs the offline self-test, performs retained/discovery cleanup, switches systemd and verifies the service.

## Enable the new candidate COP estimator on the reference monobloc

Because the current config is preserved verbatim, add these keys to `config.yml` when ready:

```yaml
unit:
  topology: monobloc
  model: AHZ-044HCDS1

energy:
  candidate_cop:
    enabled: true
```

Optional explicit overrides (numeric values override the profile):

```yaml
energy:
  candidate_cop:
    thermal_0a_kw_per_raw: 0.05
    standby_w: 8
    circulation_w: 99
    fan_fallback_w: 82
```

The generic example leaves the estimator disabled and the model at `auto`.

## MQTT semantic change

`telemetry/aux/water_flow_l_min` is withdrawn. Use:

- `telemetry/aux/water_flow_raw` for protocol evidence;
- `telemetry/aux/water_flow_m3h_candidate` for the configurable engineering candidate.

## Rollback

    ./rollback_v0.5.5.sh

Rollback restores v0.5.4 and removes v0.5.5-only discovery/retained entities.
