# Sources used for v0.5.5

## Local controlled evidence

Primary evidence is the reference AHZ-044HCDS1 installation: synchronized wired-controller screenshots, H-NET/P1P2 captures from 2026-09-18/19, and an independent whole-unit electricity meter. The new semantic promotions are limited to relationships demonstrated by those captures.

Key empirical results:

- IDU event parameters `05/07/08/09` synchronized with gas/liquid/water-out/water-in temperatures.
- IDU `0A` integrated at `0.05 kW/raw` produced about 16.78 kWh through the uploaded snapshot versus 17.0 kWh native Output Total(Day) on 2026-09-19.
- AUX `f[40]=14` coexisted with wired-controller flow around 1.391..1.410 m3/h, disproving direct L/min.
- Whole-unit power was about 8 W in true standby and about 99 W during circulation with compressor off.
- ODU event `11` closely tracks F2 compressor frequency; event `0F` tracks the corresponding F2 liquid-temperature candidate.

## Public documentation

- Hisense Hi-Therma Service Handbook: monobloc component/control data, WP1 PWM semantics, diagnostic fan-step/abnormal-fan behavior and monobloc component tables.
- Hisense AHZ-044HCDS1 product/technical sheets: monobloc topology, nominal hydraulic data and variable-speed DC circulator.
- Alessio Valeri public H-Link/H-NET reverse engineering: OP6C WATER FLOW / WATER PUMP SPEED labels and ODU F2 layouts used by the project.

Fan nominal/model metadata in the AHZ-044 profile is engineering metadata for residual estimation; the actual fan step/RPM field is not yet decoded on H-NET and therefore the runtime uses an explicitly configurable fallback.

## Documentation consolidation

The v0.5.5 `Documentation/` knowledge base is derived from the project's own release history, protocol notes, validation/replay outputs, synchronized reference-installation captures/screenshots and the public documentation already traced in this file and prior `SOURCES_v0.5.x.md` files. No candidate was promoted solely because it was convenient to document it.
