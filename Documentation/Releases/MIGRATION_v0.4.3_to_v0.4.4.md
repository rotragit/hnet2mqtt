# Migration v0.4.3 -> v0.4.4 (validated Hi-Mit-less installation)

Prerequisites:

- physical Hi-Mit disconnected;
- P1P2Monitor firmware already flashed with `HNET_MONITORACK`;
- local ACKs observed as `29 06` after `0x49` data frames;
- do not run any separate Python/MQTT ACK responder.

Recommended flow:

1. stop the previous hnet2mqtt process cleanly;
2. install this directory beside v0.4.3, not over it;
3. copy the previous `config.yml` and `hnet2mqtt_energy.json` into v0.4.4;
4. run `configure_himitless.py config.yml` to create a timestamped backup and set the validated 0x29/0x49/firmware-ACK/control keys;
5. run `selftest.py`;
6. start v0.4.4 in the foreground and observe `diagnostic/#`, `state/#`, and `telemetry/system/#` before daemonizing it.

With `always_refresh_before_write: true`, one Home Assistant control action is queued while a fresh OP61 is requested. The daemon waits for the supplemental response chain to settle and then performs the normal locked-command / verification / unlock transaction.
