# Open questions and next experiments

This file is the active reverse-engineering backlog for v0.5.5+.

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

## 3. Multi-day validation of IDU `0x0A`

The 2026-09-19 full-day raw capture integrates to **23.405 kWh** using `raw * 0.05 kW`. The earlier partial value through ~19:39 was 17.148 kWh, so the integration logic itself is consistent. However, the wired panel's date-labelled history has changed across observations and has displayed future-dated non-zero values; it is therefore not yet a reliable calendar reference.

A new hypothesis is that delivered heat continues during the 2–3 minute pump post-run after `0x0A` has already returned to zero. Across 2026-09-19 these tails total about 14.4 minutes. Using the still-candidate `flow_raw * 0.1 m3/h` conversion gives ~1.383 kWh of post-run hydraulic energy.

Needed:

- a clean clock-stable midnight-to-midnight panel day with no date/time correction or power-cycle;
- compare both **incremental** and daily panel Output against the raw capture;
- quantify post-run thermal delivery with synchronized flow/Tin/Tout;
- several complete days and different operating regimes;
- observe behavior during defrost and mixed services.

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
First measurements from a Hi-Therma Split 8 kW (indoor-unit power per pump speed, flow scaling, field comparison with the wired controller) are collected in `SPLIT_HITHERMA.md`.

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
