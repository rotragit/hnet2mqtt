# hnet2mqtt Documentation

This directory is the maintained technical documentation for the HNET / `hnet2mqtt` project.
It complements the root `README.md`, which remains the short installation/runtime entry point.

The project reverse-engineers the Hisense Hi-Therma H-NET/P1P2 traffic used by the wired/Hi-Mit controller ecosystem, publishes observed state over MQTT/Home Assistant, and implements a conservative virtual Hi-Mit controller path. The reference installation is a **Hisense AHZ-044HCDS1 monobloc**.

## Documentation map

- [PROJECT_HISTORY.md](PROJECT_HISTORY.md) — chronological reconstruction of the project, including corrections and why they were made.
- [PROTOCOL_CURRENT_STATE.md](PROTOCOL_CURRENT_STATE.md) — current protocol model, roles, opcodes, parameters and confidence level.
- [CONTROL_AND_TRANSPORT.md](CONTROL_AND_TRANSPORT.md) — virtual Hi-Mit, ACK timing, self-origin handling and safe write transactions.
- [TELEMETRY_AND_EVENTS.md](TELEMETRY_AND_EVENTS.md) — System, IDU, ODU and AUX telemetry, sparse event streams and freshness rules.
- [ENERGY_AND_COP.md](ENERGY_AND_COP.md) — OP93/OP94, native OP64 Output energy, live thermal candidate `0x0A`, residual electrical model and COP calculation.
- [MONOBLOC_PROFILES.md](MONOBLOC_PROFILES.md) — model-specific engineering profiles; currently the AHZ-044HCDS1 reference profile.
- [REVERSE_ENGINEERING_METHOD.md](REVERSE_ENGINEERING_METHOD.md) — evidence levels, capture method, controlled tests and rules for promoting a mapping.
- [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) — unresolved fields/tests and the next useful experiments.
- `Releases/` — release notes, migration notes, source traceability and changelog snapshots.
- `Validation/` — validation/replay outputs shipped with the release, including the complete 2026-09-19 full-day energy reconstruction (`VALIDATION_V055_FULL_DAY_20260919.md`).
- `Reference/` — copies of the detailed legacy protocol notes and selected operational reference material.

## Evidence vocabulary

The documentation deliberately separates protocol truth from engineering inference:

- **CONFIRMED** — directly established by controlled differential tests, synchronized controller/bus observations, or an authoritative public field definition that matches captures.
- **STRONG CANDIDATE** — strongly supported by independent measurements/correlation, but not formally defined or not yet validated across enough systems/days.
- **CANDIDATE** — useful hypothesis exposed explicitly with candidate naming.
- **OPEN** — not mapped; raw evidence is retained.
- **WITHDRAWN** — an earlier interpretation contradicted by later evidence. It remains documented so the project does not repeat the same mistake.

## Documentation maintenance rule

Starting with v0.5.5, every protocol or behavioral change must update the relevant file in this directory in the same release. A change is not considered complete if only code or MQTT names are changed.

At minimum, each future release should update:

1. the relevant topical document(s);
2. `PROJECT_HISTORY.md` when the change alters project understanding;
3. `OPEN_QUESTIONS.md` when an uncertainty is closed or a new one is introduced;
4. release/migration/source traceability under `Releases/`;
5. validation evidence under `Validation/` when new replay or controlled-test evidence exists.

Do not silently promote a candidate to a confirmed mapping. The evidence that justifies the promotion must be recorded.
