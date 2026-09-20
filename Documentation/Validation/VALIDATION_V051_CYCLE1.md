# v0.5.1 validation evidence: Cycle1 2026-09-10

Reference installation: Hisense AHZ-044HCDS1 monobloc, physical Hi-Mit
disconnected, virtual System/AUX Hi-Mit roles active.

Observed AUX sequence around Cycle1 start:

    before Cycle1: water_flow=0, WP1 PWM command=100
    Cycle1 accepted: System pump_status_raw=128 / pump_running=ON
    first AUX after start: water_flow=37, WP1 PWM command=5
    subsequent AUX: mostly water_flow=12..14, WP1 PWM command=5

Alessio's OP6C mapping identifies these fields as WATER FLOW and WATER PUMP
SPEED. Hisense's EC WP1 documentation explains command 5 as the high/max-speed
end of the PWM command range and 100 as standby. AHZ-044 nominal flow around
12.7-12.8 L/min is consistent with the steady decoded 12-14 L/min.

A real ODU F2 frame at 17:17:51 was:

    23001C010001FFF20310800E0122800F641F020C00000102F1D00077

Using Alessio's correct 28-byte offsets it decodes to:

    outdoor temperature     16 C
    evaporator gas          14 C
    discharge temperature   34 C
    IDU liquid candidate    15 C
    compressor frequency    31 Hz
    compressor current       2 A
    EVO opening             12 %

This proves the v0.5.0 zero current/frequency problem was an offset error.
Independent whole-heat-pump input during the low-load run was about 550-650 W.

OP94 changed with machine activity, but is retained only as `op94_value_raw`.
The native OP93/OP94 cadence is about 300 s; no Wh/kW unit or integration window
is assigned. Hisense documentation confirms internal estimated capacity/power is
possible without an external power meter, so locating those native fields is the
next energy-mapping priority.
