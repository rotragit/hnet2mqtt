# hnet2mqtt v0.5.3 release notes

Purpose: instrument controlled Hi-Therma feature toggles without assigning
semantics before bus evidence exists.

## Added

- OP61 parameters 23..37 retained as raw state.
- Arbitrary OP63 parameter IDs retained as raw event evidence.
- Parameter-change log lines with OP, parameter ID, name, old value and new value.
- Read-only Cycle 1 / Cycle 2 Water ECO states from CYCLE MODE bits 0/1.
- Conservative Remote Command preservation guard for non-zero unmapped System
  state and room ECO state.
- Rollback cleanup for v0.5.3-only retained MQTT state.

## Unchanged

- P1P2MQTT firmware and fast ACK rules.
- OP93/OP94 decoding and candidate electrical telemetry from v0.5.2.
- Validated mode/setpoint/cycle/DHW command bytes.
- Transactional WRITE_LOCK1/2 command/unlock sequence.
- OP60/OP65 topology and controller-limit decoding.

No new Home Assistant Discovery entities are intentionally added in this
instrumentation release.
