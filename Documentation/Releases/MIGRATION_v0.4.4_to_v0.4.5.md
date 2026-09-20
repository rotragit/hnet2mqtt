# Migration v0.4.4 -> v0.4.5

1. Install v0.4.5 in a new directory; do not overwrite the running v0.4.4 tree in place.
2. Keep the supplied `config.yml`: it is based on the validated v0.4.4 Hi-Mit-less configuration and adds the controller-profile cache.
3. The supplied `hnet2mqtt_controller_profile.json` is seeded from the historical OP60/OP65 frames captured on this installation, so Cycle2/DHW/Pool topology and C1/C2 HEAT limits are available immediately after restart.
4. Copy `hnet2mqtt_energy.json` from v0.4.4 if preserving accumulated candidate thermal-energy totals is desired.
5. Create the new virtual environment and install `requirements.txt`.
6. Run `python3 selftest.py` before changing systemd.
7. Replace the systemd unit with the supplied `hnet2mqtt.service`, run `systemctl daemon-reload`, then restart the service.
8. Verify `diagnostic/controller_configuration`, `diagnostic/controller_limits`, `diagnostic/installation`, and the retained Home Assistant discovery entities.

The profile cache is passive: loading it never transmits anything on H-NET. A later valid live OP60/OP65 replaces the cached frame automatically.
