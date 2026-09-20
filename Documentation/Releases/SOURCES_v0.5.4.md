# Sources used for v0.5.4

- Live v0.5.3 source archive supplied from the reference installation on 2026-09-18.
- Included NDJSON capture corpus for 2026-09-12 through 2026-09-18.
- Controlled 2026-09-18 Favourite-menu tests performed by the user with labelled actions:
  - Quiet Mode ON/OFF (two cycles);
  - Night Mode ON/OFF;
  - Auto Heat ON/OFF;
  - Holiday ON/OFF;
  - DHW Boost ON/OFF;
  - panel Locking.
- Multi-day native OP93/OP94 progression used to derive the packed controller date/time.
- Existing project reverse-engineering references and previously validated System/AUX/ODU mappings retained from v0.5.3.

Key evidence promoted in v0.5.4 is differential and locally controlled. Features for which no dedicated frame was observed are documented as such rather than assigned speculative opcodes. The earlier temporary `dhw_boost_candidate` experiment is explicitly withdrawn: the labelled Auto Heat test identifies parameter 22 bit `0x08` as Auto Heat.
