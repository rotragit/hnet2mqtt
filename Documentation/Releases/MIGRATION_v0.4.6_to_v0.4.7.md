# Migration v0.4.6 -> v0.4.7

v0.4.7 adds active AUX polling. The order below is safety-critical because
every `0x79` AUX data response needs a fast local `2F 06` ACK.

## Preconditions

- The physical Hi-Mit remains disconnected.
- No other process sends `0x29` or `0x2F` traffic.
- The existing v0.4.6 service is healthy and the controller is unlocked.

## Upgrade order

1. Stop `hnet2mqtt.service` and verify that it is inactive.
2. Copy this file to the compilation computer:

       firmware/P1P2MQTT_HNET_MONITORACK_v046_to_v047.patch

   From the root of the same P1P2MQTT source tree used for v0.4.6, check and
   apply it:

       git apply --check /path/P1P2MQTT_HNET_MONITORACK_v046_to_v047.patch
       git apply /path/P1P2MQTT_HNET_MONITORACK_v046_to_v047.patch

   This patch was generated from the supplied `~/P1P2_reference_snapshot`
   source snapshot and specifically upgrades its v0.4.6 early-ACK block. If
   the check fails, do not force it: the local source differs from the snapshot.
3. Build and flash the ATmega firmware. The new hook retains `0x49 -> 0x29`
   and adds `0x79 -> 0x2F` local ACK handling.
4. Install v0.4.7 in `~/hnet2mqtt_v0_4_7`; do not overwrite v0.4.6.
5. Copy these persistent files from v0.4.6:

       cp ~/hnet2mqtt_v0_4_6/hnet2mqtt_energy.json \
          ~/hnet2mqtt_v0_4_7/
       cp ~/hnet2mqtt_v0_4_6/hnet2mqtt_controller_profile.json \
          ~/hnet2mqtt_v0_4_7/

6. Create `.venv`, install `requirements.txt`, and run `python3 selftest.py`.
7. Install the supplied systemd unit, reload systemd, and start the service.

## Required configuration

The supplied validated `config.yml` contains:

    virtual_remote:
      firmware_auto_ack: true
      mqtt_ack_experimental: false
      aux_poll_enabled: true
      aux_poll_interval: 12.0
      firmware_auto_ack_aux: true

    home_assistant:
      publish_unobserved_telemetry: false

Do not enable `aux_poll_enabled` with the v0.4.6 firmware hook. To install the
Python service before reflashing, temporarily keep both `aux_poll_enabled` and
`firmware_auto_ack_aux` false; DHW/AUX telemetry will remain unavailable.

## Expected live sequence

Within about 15 seconds of virtual takeover:

    2F 00 0A CA A0 01 01 6C 00 0C
    79 06
    79 ... 6C 3E ...
    2F 06

Expected retained diagnostics:

- `hisense_hnet/diagnostic/aux_poll_active` = `ON`
- `hisense_hnet/diagnostic/aux_status_seen_count` increasing
- `hisense_hnet/diagnostic/firmware_auto_ack_aux_seen_count` increasing
- `hisense_hnet/diagnostic/firmware_auto_ack_conflict` = `OFF`
- `hisense_hnet/diagnostic/physical_himit_present` = `OFF`
- `hisense_hnet/telemetry/aux/dhw_temperature` has a numeric value

Home Assistant telemetry entities are now observation-driven. Unknown
telemetry configuration topics are tombstoned automatically; a valid field is
discovered when its first state is decoded. Deleting the MQTT integration or
the device manually is not required for this upgrade.
