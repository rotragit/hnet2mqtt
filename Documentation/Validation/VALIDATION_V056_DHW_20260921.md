# v0.5.6 controlled DHW / OP64 validation — 2026-09-21

## Test window

Reference installation: Hisense AHZ-044HCDS1 monobloc.

- real/HA baseline: approximately 20:07;
- DHW manually started: approximately 20:08;
- DHW manually stopped: approximately 21:06;
- controller clock observed exactly one hour behind real/HA time;
- tank sensor: 44 C before run, 48 C at stop, 49 C shortly after stop;
- target: 55 C, so the run was intentionally stopped before target.

## Wired-controller Output values

```text
before run          14.4 kWh
at/near shutdown    17.1 kWh
shortly after       20.4 kWh
```

The apparent 3.3 kWh post-shutdown jump is not physical heat produced in a few minutes. It is explained by OP64 bucket closure.

## OP64 evidence

Before the controlled run, the day's non-zero OP64 buckets were:

```text
0.1 + 3.2 + 3.4 + 0.8 + 3.7 + 3.2 = 14.4 kWh
```

During/at the end of the controlled run:

```text
controller 19:36  raw 27  -> 2.7 kWh
controller 20:07  raw 33  -> 3.3 kWh
```

Therefore:

```text
14.4 + 2.7 + 3.3 = 20.4 kWh
```

This exactly reproduces the wired-controller Output(Day) at its 0.1 kWh display resolution.

## Decoder conclusion

On the reference installation:

```text
OP64 frame[8:12] = packed controller-local date/time
OP64 frame[16]   = Output-energy bucket raw
scale            = 0.1 kWh/raw
```

Identical retransmissions are present in the raw capture and must be deduplicated before aggregation.

IDU event `0x0A` remains valuable as a live thermal-power candidate, but OP64 is the preferred native daily thermal-energy source.
