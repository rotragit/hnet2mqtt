# hnet2mqtt v0.5.2 release notes

## Baseline

Built directly from the live v0.5.1 source archive supplied from the running
installation.

Source archive SHA-256:

    c8a0f71116eb3eb90704035b259f138708c753a18266fa4f4fcea4281209fea7

Firmware, System/AUX ACK handling, virtual Hi-Mit ownership, active control
frames, WRITE_LOCK1/2 sequencing and transaction recovery are unchanged.

## OP93 / OP94 interval telemetry

Long capture analysis on 2026-09-12/13 produced hundreds of native OP93/OP94
exchanges. The key observations are:

- native OP93 continues at about 299.7 s even while the compressor is idle;
- every normal OP94 follows an OP93 request immediately;
- start/stop transients show OP94 describing the preceding request window rather
  than the instantaneous ODU state;
- correlation of OP94 raw with preceding-window mean compressor current was
  about 0.995, substantially stronger than instantaneous correlation;
- a missed OP94 response does not turn the following bucket into a 10-minute
  quantity, therefore OP94-to-OP94 elapsed time must not be used as the power
  basis.

v0.5.2 tracks OP93 request intervals, OP94 pairing, response latency and missing
responses. It preserves `op94_value_raw` and publishes explicitly-candidate
engineering values:

    electrical_energy_interval_candidate_wh = op94_value_raw
    electrical_power_avg_candidate_w = raw * 3600 / paired_OP93_interval_seconds

The `1 raw ~= 1 Wh` scale is strongly supported by comparison with an independent
whole-heat-pump electricity meter, but remains labelled candidate because the
OP94 field definition itself has not been published.

Every OP94 bucket is force-published, including repeated values and zero.

## AUX cleanup

The v0.5.1 compatibility aliases are removed:

    telemetry/aux/water_flow_raw
    telemetry/aux/water_pump_speed_raw

Canonical fields remain:

    telemetry/aux/water_flow_l_min
    telemetry/aux/wp1_pwm_command_percent

Their old Home Assistant discovery and retained state are tombstoned during
upgrade.

## MQTT retained garbage collection

The release adds `mqtt_gc.py` and `mqtt_discovery_manifest_v0.5.2.json`.
`install_v0.5.2.sh` now:

1. validates the release offline;
2. stops v0.5.1 only after self-test success;
3. backs up retained topics selected for deletion;
4. removes unsupported hnet2mqtt-owned Home Assistant discovery and withdrawn
   retained state;
5. always treats historical discovery pointing at `HI-THERMA/...` as legacy;
6. starts v0.5.2 and performs a post-start retained audit.

The cleanup is deliberately selective and never clears the whole
`hisense_hnet/#` namespace.

Rollback tombstones v0.5.2-only discovery/state before v0.5.1 is restarted.

## Experimental local thermal integration

The flow x delta-T integrator remains opt-in and disabled by default. When it is
disabled, v0.5.2 no longer recreates experimental retained thermal values on
startup; the installer garbage collector removes stale retained values left by
older releases.
