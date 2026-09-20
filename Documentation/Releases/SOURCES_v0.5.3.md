# Sources used for v0.5.3

- Live hnet2mqtt v0.5.2 source tree supplied from the reference installation.
- Existing H-NET captures and v0.5.2 regression corpus included in the release.
- Hisense Hi-Mit II 1.3.8 APK/XAPK supplied for project analysis; Hi-Therma
  controlDid analysis establishes Cycle 1/2 Water ECO semantics and identifies
  additional Night/Quiet/DHW Boost/lock/OTC controls for future bus mapping.
- Hisense Hi-Therma technical catalogue already used by the project for room,
  ECO, Night Shift, Quiet Mode and DHW Boost behavior.
- Public Hisense H-NET reverse-engineering notes previously cited in the project
  for the System Controller parameter and CYCLE MODE bit layout.

v0.5.3 deliberately separates semantic evidence from bus-byte evidence: fields
without a confirmed H-NET mapping remain raw.
