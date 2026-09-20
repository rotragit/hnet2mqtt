# hnet2mqtt v0.5.0 release notes

> **Historical note (superseded by v0.5.1):** the OP94 `raw == Wh` / average-kW interpretation below was a v0.5.0 engineering candidate and was withdrawn after the 2026-09-10 independent-meter test.


## Baseline

This release was prepared from the supplied `hnet2mqtt_v0_4_8` archive with
SHA-256:

    b583c77af0f5fbd035eed947a259746b329f724a63155ee34ccd56dada037131

No older hnet2mqtt tree was used as the application baseline.

## Main additions

- Passive recognition of the periodic IDU `OP93` / ODU `OP94` exchange.
- Raw publication of the OP94 candidate interval field and full payload.
- Candidate electrical input energy for the previous roughly five-minute bucket:

      electrical_energy_5min_candidate_wh = OP94 bytes 15..16, big-endian

- Candidate average electrical input power:

      P[kW] = energy[Wh] * 3.6 / interval_seconds

  with 300 seconds as the nominal protocol bucket (`raw * 0.012 kW`).
- Independent OP94 cadence/freshness diagnostics and Home Assistant availability.
- Documentation now separates direct/observed raw values, engineering candidates,
  topology-specific address mappings and verified control behaviour.

## Candidate status

The OP94 interpretation is intentionally **not** declared verified. It is based
on strong correlation and transient behaviour against ODU F2 current over the
preceding five-minute interval, but still needs comparison with an external
meter and preferably another Hisense installation.

The existing thermal-output calculation from water flow and inlet/outlet delta-T
also remains candidate because the H-NET water-flow scaling has not yet been
independently calibrated.

## Firmware baseline included

`firmware/P1P2MQTT_HNET_UNIFIED_v050.patch` consolidates the current known-good
Hisense changes against reference P1P2MQTT commit `2b0f077`:

- H_SERIES read-back mismatch no longer aborts TX via `ERROR_BE`;
- H_SERIES `RB_SIZE` is increased from 65 to 81;
- early local System/AUX ACK is generated in P1P2Monitor (`0x49 -> 0x29`,
  `0x79 -> 0x2F`).

The numeric address pairs are verified on the reference installation and are
not assumed universal.

Timing wording is corrected: representative physical Hi-Mit ACKs are around
2 ms (historical AUX median 3.538 ms), while the working firmware System ACK
has been observed around 4-5 ms. The latter has been sufficient on the reference
installation.

## Offline validation

The release self-test covers OP93/OP94 framing, a synthetic checksum-valid
151 Wh OP94 bucket, 1.812 kW at a 300 s basis, retained-topic cleanup,
Home Assistant OP94 freshness and the unified firmware installer.

This validates decoder behaviour and arithmetic, not the physical-unit meaning
of the candidate OP94 field.
