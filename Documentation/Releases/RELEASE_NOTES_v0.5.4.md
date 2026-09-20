# hnet2mqtt v0.5.4 release notes

v0.5.4 consolidates the 2026-09-18 controlled findings into the validated v0.5.3 codebase.

## Included

- Packed OP93/OP94 controller date/time decode and timestamped OP94 electrical-energy buckets.
- Read-only Cycle 1/2 Water ECO, Auto Heat, Quiet Mode and Night Mode state with Home Assistant discovery.
- Correct Auto Heat mapping: System parameter 22 bit `0x08` (`0x80 <-> 0x88`).
- OP90 Quiet/Night decode from controlled Favourite tests.
- Stronger self-origin handling with a 60-second non-consuming exact-wire ledger in addition to the existing echo-latency matcher.
- Regression that ACK alone never confirms requested semantic state.
- v0.5.4 MQTT discovery manifest, upgrade cleanup and rollback-to-v0.5.3 tooling.

## Explicitly not included

- No DHW Boost write or state bit is invented. The temporary parameter-22 Boost candidate is removed because labelled testing proved that bit is Auto Heat.
- No synthetic Quiet/Night/Auto Heat writes are sent; only receive-side mappings are considered verified.
- Holiday and Favourite panel Locking remain local/no-dedicated-frame observations.
- OP94 engineering units remain candidate (`raw ~= Wh`); no instantaneous-power claim is introduced.

## Safety invariant

A locally transmitted frame, its bus/MQTT echo, and a transport ACK are not state confirmation. State-changing transactions complete successfully only after authoritative controller feedback reflects the requested state. Otherwise the fail-safe unlock preserves the freshest observed state.
