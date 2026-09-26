# Open questions and next experiments

This file is the active reverse-engineering backlog for v0.5.7+.

## 1. Outdoor fan step and actual RPM — highest priority

Hisense documentation indicates that the ODU internally knows fan step and detects abnormal fan speed; the installed fan motor has speed feedback. The normal captured telemetry has not yet yielded a confirmed fan step/RPM field.

Why it matters:

- determine whether the 82 W ODU-active residual varies materially by operating regime/model; fan RPM/step discovery is low priority unless it appears naturally in captures;
- improve corrected electrical energy/COP;
- expose useful diagnostic state;
- understand fan-fault detection behavior.

Method:

- retain every unknown ODU event ID;
- inspect fields that go to zero when the fan is physically stopped;
- correlate candidate values with startup, modulation, Quiet/Night and defrost;
- if service/checking mode can display Outdoor Fan Step/RPM, capture that display simultaneously with H-NET.

A previously considered F2 field taking values `80..150` is **not accepted as fan speed/step**, because it remains non-zero while the unit is truly idle.

## 2. Exact AUX water-flow encoding

Known:

- field is flow-related;
- raw reaches zero with circulation stop;
- direct L/min is wrong;
- `raw * 0.1 m3/h` is numerically plausible around several observed points but lacks high-resolution proof.

Needed:

- more synchronized controller-flow screenshots at different flow rates;
- persistent-state search for hidden multi-byte representations;
- controlled pump/service modes if available.

Until solved, use `water_flow_raw > 0` for circulation state and treat physical conversion as candidate.

## 3. Cross-model validation of OP64 and live-power scale of IDU `0x0A`

The 2026-09-21 controlled test resolves the daily thermal-energy path on the reference installation: OP64 `frame[16] * 0.1 kWh` reconstructs the wired-controller Output(Day) exactly, including the pre-test 14.4 kWh and the controlled +6.0 kWh DHW increment.

Remaining work:

- validate OP64 scale/layout on additional Hisense models and split systems before calling it universal;
- determine the precise physical definition and scaling of live IDU event `0x0A`;
- compare `0x0A` against OP64 bucket energy over several isolated cycles and defrost events.

`0x0A` is no longer required to obtain authoritative daily thermal Output on the reference unit.

## 4. Multi-day validation of corrected electrical energy

Current AHZ-044 profile closes one reference-day meter balance very closely, but fan fallback was calibrated from that same residual.

Needed:

- independent subsequent days using unchanged parameters;
- compare OP94-only and corrected totals to external meter;
- quantify systematic bias by operating regime and outdoor temperature.

## 5. What exactly is included in OP94?

Hisense documentation describes internal electrical-consumption estimation from ODU inverter feedback plus heater outputs, but it is not yet proven whether fan, pumps or specific electronics are included in OP94.

Dynamic fan decoding plus external-meter comparison may help separate these terms.

## 6. Monobloc model identification

Find whether any configuration/event frame exposes a stable model/product identifier. Do not infer model from operating ranges.

Multiple physical models are required before claiming a universal mapping.

## 7. More monobloc profiles

After identifying exact component tables and collecting independent measurements, add other Hisense monobloc models. Keep explicit YAML override support.

Split systems are intentionally out of scope until their load boundaries are measured separately.

## 8. DHW Boost

The menu action produced no dedicated immediate H-NET frame when tested outside an active DHW-production transition.

Next test: toggle DHW Boost while DHW is actively producing and capture the full event sequence. Do not invent an opcode before that test.

## 9. Holiday and panel Locking

No immediate dedicated H-NET frame was seen in controlled tests. Panel Locking is local child/panel lock. Holiday likely involves local scheduling, but this is not formally proven.

## 10. OP60/OP65 remaining fields and System params 23..37+

Retain raw values and look for controlled opportunities to map them. The preservation guard should remain conservative until safe write representations are known.

## 11. External panel bus

The wired controller/panel used to display Energy Data is on a **different bus** from the H-NET/P1P2 segment being decoded. Panel history is therefore an independent reference, not evidence that navigating a panel page must generate an H-NET request.

This distinction must remain explicit in future analysis.


## Closed in v0.5.7

- IDU 0x06 DHW tank temperature.
- IDU 0x08 PHEX outlet temperature.
- AUX OP6C f[40] / IDU OP9F f[20] coarse WATER FLOW semantic.
- Former ODU F2 IDU-liquid candidate: disproved and withdrawn.

## Still open

- Exact high-resolution flow representation, if exposed anywhere on H-NET 1/2.
- Exact semantic/scale of IDU 0x0A beyond being output/capacity-related.
- Exact semantic of ODU sparse parameter 0x0F after withdrawal of the liquid-temperature alias.
