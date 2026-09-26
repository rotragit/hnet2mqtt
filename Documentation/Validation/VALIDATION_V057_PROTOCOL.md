# v0.5.7 protocol validation summary

Status vocabulary: CONFIRMED = synchronized direct/cross-installation evidence; STRONG = consistent evidence but incomplete enum/scale; WITHDRAWN = previous semantic contradicted by later evidence.

| Field | v0.5.7 status | Meaning |
|---|---|---|
| IDU 0x03 | STRONG | active/operational water target |
| IDU 0x05 | CONFIRMED | IDU gas temperature |
| IDU 0x06 | CONFIRMED | DHW tank temperature |
| IDU 0x07 | CONFIRMED | IDU liquid temperature |
| IDU 0x08 | CONFIRMED | PHEX outlet temperature |
| IDU 0x09 | CONFIRMED | water inlet temperature |
| IDU 0x0A | raw only | output/capacity-related quantity; 0.05 kW/raw withdrawn |
| AUX OP6C f[40] | CONFIRMED semantic | WATER FLOW raw; 0.1 m3/h/raw only approximate |
| IDU OP9F f[20] | CONFIRMED semantic | same coarse WATER FLOW raw |
| ODU F2 f[15]/f[23] | WITHDRAWN | not promoted as IDU liquid temperature |
| ODU event 0x11 | CONFIRMED | compressor frequency |
| ODU event 0x0F | raw only | semantic open after F2 label withdrawal |
| OP64 f[16] | CONFIRMED | thermal Output interval, 0.1 kWh/raw |
