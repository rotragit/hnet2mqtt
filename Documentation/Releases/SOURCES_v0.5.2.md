# Sources and evidence for v0.5.2

v0.5.2 inherits the protocol/source baseline documented in `SOURCES_v0.5.1.md`.
No firmware or control semantics are changed.

The OP93/OP94 refinement is based on the reference-installation capture collected
2026-09-12/13 with hnet2mqtt v0.5.1. The focused analysis covered hundreds of
OP93/OP94 pairs and ODU F2 samples. It established the preceding-window behavior
from cadence, idle periods, start/stop transients and correlation against the
preceding five-minute ODU load. Independent whole-unit electrical metering
supports, but does not formally prove, the candidate scale `1 raw ~= 1 Wh`.

Alessio Valeri's published H-NET mapping remains authoritative for fields he has
identified on the AHZ-044/080 platform. Hisense Technical/Installation/Service
Handbook energy-configuration documentation remains the supporting source for the
fact that the controller can estimate electrical consumption from ODU inverter
feedback plus configured heater outputs without an external power meter.
