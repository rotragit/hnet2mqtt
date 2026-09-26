# Publication notes for v0.5.7

Release base: v0.5.6-work (`faf7f7c`).

This release changes decoder semantics and MQTT naming only. It does not change H-NET control frames, lock/unlock behavior, firmware ACK handling or P1P2MQTT firmware requirements.

Before publishing, run `python3 selftest.py`, verify the v0.5.7 discovery manifest, and review `Documentation/Releases/MIGRATION_v0.5.6_to_v0.5.7.md`.
