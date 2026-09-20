# hnet2mqtt v0.5.5 release notes

v0.5.5 incorporates the 2026-09-18/19 synchronized remote-controller, long-capture and external-meter findings without promoting unproven protocol semantics to confirmed facts.

## New protocol decoding

- Sparse IDU parameter/value events are decoded generically and all IDs are retained raw. Validated live mappings: `05` gas temperature, `07` liquid temperature, `08` water outlet, `09` water inlet.
- IDU `0A` is exposed as native thermal-output candidate. The AHZ-044 reference profile uses `0.05 kW/raw`; daily integration matched the native Output Total(Day) closely on 2026-09-19.
- Sparse ODU event `11` is promoted to compressor frequency; `0F` is exposed as the event-stream liquid-temperature candidate; unknown ODU event IDs remain raw.
- AUX water flow is corrected from the old literal-L/min interpretation to `water_flow_raw` plus configurable `water_flow_m3h_candidate`.

## Candidate corrected COP

A new optional estimator combines:

- native thermal candidate integrated from IDU `0A`;
- paired OP94 electrical interval energy;
- configurable residual whole-unit states for standby and circulation;
- configurable outdoor-fan fallback while the compressor is active.

For `AHZ-044HCDS1` the built-in profile currently contains: `thermal_0a_kw_per_raw=0.05`, `standby_w=8`, `circulation_w=99`, `fan_fallback_w=82`. These are installation/model candidates and can all be overridden.

Published daily values include separate contributions and both `cop_op94_candidate` and `cop_corrected_candidate`, so the correction remains auditable rather than hidden in one number.

## Scope and safety

- Energy residual profiles are monobloc-only in this release. Split systems require separate load-boundary validation.
- No new control writes are introduced. Existing transactional lock/command/observed-state/unlock handling is unchanged.
- Fan step/RPM is not yet decoded; the profile therefore uses a fallback fan power. v0.5.5 retains unknown ODU event parameters to support finding that field in future captures.

## Upgrade

Use `install_v0.5.5.sh`. The installer preserves the existing v0.5.4 configuration and mutable state. Because the existing YAML is preserved, enable the new estimator explicitly (or add explicit numeric overrides) after upgrade.

## Documentation tree

The package now includes `Documentation/` as the maintained technical knowledge base. It consolidates the project history, current confirmed/candidate mappings, control/transport safety rules, telemetry/event semantics, energy/COP derivation, monobloc profiles, reverse-engineering method, open questions, release traceability and validation outputs. Future protocol/behavior changes are expected to update this documentation in the same release.
