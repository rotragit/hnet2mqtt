# Hi-Therma Split: OP66, AUX byte 29/12, validation note (2026-12-12 to 2026-12-15)

Installation: Hisense Hi-Therma Split 8 kW (indoor AHM-080HCDSAA), new wired master controller, no Hi-Mit;
P1P2MQTT bridge on H-NET with firmware-local ACK (`L5`), hnet2mqtt as virtual Hi-Mit (AUX poll 60 s, control disabled).

## OP66
Frame (captured 2026-12-12 21:38 after `29 00 09 CA A0 01 01 61`, repeated unchanged ~2x/hour on state changes):

```text
4900300101010066003E004100143222EC142C19060616160C16160C00000000000000000000000000000000000000E1
```

Wired controller, Configuration > Space Heating > Cycle 1: Water Regulation Mode OTC Point, Low Ambient 0 degC,
High Ambient 20 degC, Water Temp At Low Ambient 50 degC, At High Ambient 34 degC.
frame[12..15] = `00 14 32 22` = 0 / 20 / 50 / 34. frame[16..19] = `EC 14 2C 19` = -20 / 20 / 44 / 25 (Cycle 2, unused,
factory values). frame[11] = `0x41` (OTC Point; other modes not yet tested). Bytes 20..27 retained raw.

Differential check 2026-12-15: the curve was changed on the wired controller from 50/34 to 47/31 degC (ambient points
unchanged). The next OP66 (08:02, repeated at 08:33) carried `2F 1F` at frame[14..15]; AUX byte 29 dropped from 40 to
37 degC at 12 degC outdoor in the same minute:

```text
4900300101010066003E004100142F1FEC142C19060616160C16160C00000000000000000000000000000000000000C1
```

## AUX byte 29 (effective water target) and byte 12 (Tow3)
- Room temperature compensation factor 4: byte 29 = 42 at rest, 50 from the first AUX poll after thermostat demand
  (outdoor ~10 degC). After setting the factor to OFF on 2026-12-13: byte 29 stayed at the curve value (40..43) during
  all subsequent runs. OP61 parameter 3 stayed 40 throughout (stored fixed-mode water temperature).
- Byte 12 matched the controller "Auxsensor 1 Two3" reading (39 / 43 degC at two moments).

## AUX freshness
With `aux_poll_interval: 60` and the default `freshness_seconds.aux: 60`, all AUX entities toggled unavailable between
polls. 150 s removed the flapping; the code now enforces >= 2.5x the poll interval.
