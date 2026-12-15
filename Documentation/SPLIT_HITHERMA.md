# Hi-Therma Split: field notes (2026-12)

Installation: Hisense Hi-Therma Split 8 kW, indoor unit AHM-080HCDSAA (EC WP1 Wilo Para 25-130/9-87/iPWM1-3),
new wired master controller, no Hi-Mit. Hydraulic separator with a 50 L buffer and a secondary pump; Tow3 used as
auxiliary sensor 1 (`Two3`). Room demand from an on/off thermostat (Demand ON/OFF2). P1P2MQTT bridge on H-NET
(indoor/outdoor terminals), firmware-local ACK enabled, hnet2mqtt as virtual Hi-Mit with control disabled.
Indoor and outdoor unit are metered separately (smart plugs / kWh meter).

Status labels follow `CONTRIBUTING.md`: confirmed, candidate, unknown.

## 1. Bus values against the wired controller (Operation Data, installer mode)

Same minute, 2026-12-12 19:49 and about 20:00, compressor running:

| Controller | Controller value | hnet2mqtt value | Source |
|---|---|---|---|
| Comp. Frequence | 55 Hz | 58 Hz (ramping) | ODU event `0x11` / F2 |
| Disch. Temperature | 70 °C | 72 °C | ODU F2 |
| Evap. Liquid Temperature | 2 °C | 1 °C | ODU F2 `evap_gas_temperature` |
| EVO | 32% | 32% | ODU F2 |
| Comp. Current | 5 A | 6 A | ODU F2 |
| IDU Gas Temperature | 57 °C | 58 °C | IDU event `0x05` |
| IDU Liquid Temperature | 41 °C | 41 °C | IDU event `0x07` |
| Water Outlet PHEX Temperature | 41 / 45 °C | 41 / 45 °C | IDU event `0x08` |
| Water Inlet Temperature | 38 / 42 °C | 39 / 42 °C | IDU event `0x09` |
| Water Outlet Temperature | 39 / 42 °C | not on the bus as such | (2 to 3 K below PHEX outlet) |
| Auxsensor 1 Two3 | 39 / 43 °C | AUX byte 12 | AUX OP6C |

Confirmed: IDU event `0x08` is the plate heat exchanger outlet on this model, not the unit outlet shown as
*Water Outlet Temperature*. For heat calculations over the heat exchanger this is the right value.

## 2. Pump command, flow and indoor-unit power

Configuration > Heat Pump > Water Pump Configuration, Operation Speed Mode `Fix`, Space Speed changed in steps.
iPWM is AUX byte 38 (inverted: low = fast), flow raw is AUX byte 40, power is the indoor-unit meter while the pump runs
(standby 4 to 5 W):

| Space Speed | iPWM (byte 38) | flow raw (byte 40) | controller Water Flow Level | indoor unit |
|---|---|---|---|---|
| 100% | 5 | about 20 | 1.98 m³/h | 79 W |
| 70% | 31 | 19 to 20 | 2.02 to 2.03 m³/h | 57 W |
| 50% | 50 | 13 | not read | 31 W |

iPWM values match the Hisense installation manual table for the 3.0 HP indoor unit (10.8.3). Flow hardly changes
between 100% and 70% on this hydraulic layout but drops by a third at 50%. The controller flow value did not move
between 100% and 70% either. Candidate flow scale on this unit: raw x 0.095 m³/h, from 0x0A thermal output divided by
the PHEX delta-T at raw 19 to 20 (consistent with the existing raw x 0.1 candidate).

Note: an indoor-power threshold of 30 W (used here to detect pump running) is too high at Space Speed 50%; 15 W works.

## 3. Heating curve and effective target

See `PROTOCOL_CURRENT_STATE.md` (OP66, AUX byte 29) and
`Validation/VALIDATION_SPLIT_OTC_AUX_20261215.md` (PR #1). With room temperature compensation factor 4 and an on/off
room thermostat, the effective target rose by 8 K at every demand; setting the factor to OFF lowered the mean supply
temperature by about 5 K and the run-average COP rose by about 15 to 18% at the same outdoor temperature.
