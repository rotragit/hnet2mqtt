# v0.5.5 fan-step / RPM search — full day 2026-09-19

Source capture: complete H-NET raw day 2026-09-19, 58,312 frames, 00:00:00 through 23:59:57.

## 1. Normal ODU sparse-event stream

The ordinary `0x23 ... FF <parameter,value>` ODU sparse stream contains only two changing parameter IDs in this day:

- `0x0F`: 80 parameter updates, values 13..37; already correlated with the F2 liquid-temperature candidate.
- `0x11`: 257 parameter updates, values 0..75; already correlated with F2 compressor frequency.

No additional ordinary sparse-event parameter behaves as a fan RPM or multi-step fan command.

## 2. ODU state `0x07`

A separate ODU event form (`23 00 0A 01 00 01 01 07 vv ...`) is present 11 times, with only values `0` and `2`.

The `2` transition occurs almost exactly ten minutes after each production start:

| Production start | `0x07 -> 2` | Offset |
|---|---|---:|
| 05:20:15 | 05:30:15 | 600 s |
| 11:28:54 | 11:38:55 | 601 s |
| 11:41:56 | 11:51:43 | 587 s |
| 15:36:07 | 15:46:06 | 599 s |
| 19:47:15 | 19:57:13 | 598 s |
| 20:00:17 | 20:09:47 | 570 s |

For completed cycles the value normally returns to `0` at or immediately after production stop. The hourly extended ODU frame also reflects this `0/2` state.

This makes `0x07` interesting, but it is **not sufficient evidence for fan step or RPM**. The near-fixed ten-minute transition is more suggestive of a timed operating state than direct tachometer feedback. Because Hisense fan-step numbering semantics are not yet mapped, `0x07` should remain an open candidate rather than be rejected outright.

## 3. F2 field previously considered as fan-step candidate

The unexplained F2 byte taking decimal values `80,90,...150` is not compatible with actual fan RPM. In particular, around the 21:00 production stop it evolves:

```text
20:59:21  compressor 75 Hz   field 90
21:00:01  compressor 75 Hz   field 90
21:00:41  compressor  0 Hz   field 110
21:01:21  compressor  0 Hz   field 120
21:02:01  compressor  0 Hz   field 130
21:04:41  compressor  0 Hz   field 130
```

The non-zero, rising value after compressor stop is much more compatible with a pressure-like quantity/equalisation behaviour than with actual fan speed. The earlier low-pressure/suction-pressure hypothesis is therefore strengthened, but remains unconfirmed.

## 4. Other high-cadence frames

System `0x49/OP61` and AUX `0x79/OP6C` were screened for fields that are zero while stopped and variable while the ODU is active. The obvious matches are already attributable to operation/circulation state, pump PWM and water flow. No field shows convincing multi-step/RPM behaviour for the outdoor fan.

A `0x49/OP64` field at byte 16 changes mainly while the compressor has recently operated, but it is sampled only about every 30 minutes and correlates extremely strongly with the preceding-window compressor frequency (correlation about 0.9985; magnitude approximately half of the 30-minute mean frequency). It is therefore not a credible fan-RPM field and should be investigated separately as a compressor/load history quantity.

## 5. Conclusion / next experiment

The complete day does **not** expose a confirmed outdoor-fan RPM field in normal traffic.

The best next discriminator is a synchronized service/checking-mode observation of **Outdoor Fan Step** while the raw H-NET capture is running. Record the displayed fan step and exact time during:

1. stable normal heating;
2. startup before and after the ~10-minute mark;
3. Quiet/Night operation if available;
4. shutdown and, if encountered, defrost.

The first field to compare against the displayed fan step is ODU state `0x07`; if it does not match, continue searching diagnostic/request-specific traffic rather than assigning semantics to normal F2 bytes.
