# Reverse-engineering and validation method

## 1. Core rule

The project must prefer a raw unknown field over a confident-looking but unsupported semantic label.

Every mapping should preserve the path from observation to conclusion.

## 2. Evidence ladder

### Level A — controlled differential evidence

Best evidence. Change exactly one user-visible/controller setting and compare synchronized bus traffic before/after.

Examples:

- Quiet ON/OFF;
- Night ON/OFF;
- Auto Heat ON/OFF;
- Cycle1 setpoint 38→39→38;
- pump/circulation stop observed simultaneously on controller and power meter.

### Level B — synchronized physical measurement

Compare bus values against an independent instrument or controller display at the same moment.

Examples:

- sparse IDU `05/07/08/09` against the wired controller temperatures;
- AUX flow raw against displayed m3/h;
- 8 W standby and ~99 W circulation-only against whole-unit electricity meter.

### Level C — long-capture correlation

Useful for fields that cannot be toggled manually.

Examples:

- OP94 versus preceding-window compressor current/frequency;
- ODU event `0x11` versus F2 compressor frequency;
- candidate fan-step/RPM search.

Correlation can strongly support a mapping, but similar variables can co-vary. Prefer a controlled or independent anchor when possible.

### Level D — public documentation

Public Hisense service manuals and Alessio Valeri's H-NET reverse engineering are used to identify field names, layouts and component behavior. A documented field is promoted only when its observed framing/layout matches the reference capture.

## 3. Timestamp discipline

Keep distinct:

- bridge/host timestamp;
- controller-local OP93/OP94 datetime;
- wired-controller display clock.

The observed controller datetime can differ from host summer time. Do not “correct” timestamps by assumption.

For screenshot correlation, prefer simultaneous values (temperatures, frequency, pump state) over clock labels when the clocks are known to differ.

## 4. Differential event streams

Sparse `(parameter_id,value)` frames are differential, not complete snapshots. Analysis must maintain persistent parameter state when testing possible multi-byte encodings.

For example, searching for a hidden 16-bit flow quantity requires reconstructing all known parameter bytes over time and testing candidate ordered pairs across state updates; examining only adjacent bytes within one event frame can miss a value whose high and low bytes changed in different events.

## 5. Energy validation

Energy hypotheses need independent cumulative references where possible:

- native wired-controller daily Output history;
- independent whole-unit electrical meter;
- OP94 bucket sums;
- event-driven `0x0A` integration.

Always align time windows. A daily meter total cannot be compared directly with a partial-day protocol sum without correcting the window.

## 6. Do not use ACK as semantic evidence

An ACK is transport evidence only. It is never sufficient to prove a state transition.

Similarly, a local TX echo on the RX topic is not independent bus evidence.

## 7. Promotion checklist

Before changing a field from candidate to confirmed, record:

1. exact frame/opcode/offset or parameter ID;
2. one or more controlled/synchronized examples;
3. contradictory cases searched for;
4. whether the mapping is installation-specific or expected general;
5. impact on existing MQTT/Home Assistant semantics;
6. regression test or replay fixture when practical.

## 8. Keep disproved hypotheses

When an interpretation is disproved, document it as withdrawn rather than deleting all trace of it. This prevents later work from rediscovering and repeating the same false mapping.
