# Sources used for v0.5.6

## Local controlled evidence

Primary evidence is the reference AHZ-044HCDS1 installation on 2026-09-21:

- wired-controller `Energy Data -> Output(Day)` screenshots immediately before, at the end of, and after a controlled DHW run;
- synchronized raw H-NET/P1P2 long capture;
- Home Assistant whole-unit electrical-energy measurement used independently for the electrical side of the test.

The extracted OP64 corpus covers 2026-09-20 07:39 through 2026-09-21 21:37 and contains 77 unique controller-timestamped buckets plus 39 retransmissions.

Key results after deduplication:

```text
2026-09-20 partial capture: raw sum 161 -> 16.1 kWh
2026-09-21 complete captured controller day: raw sum 204 -> 20.4 kWh
```

For 2026-09-21, pre-test non-zero buckets sum to 14.4 kWh. The controlled DHW run adds raw 27 and 33, i.e. 6.0 kWh, yielding 20.4 kWh exactly matching the wired-controller Output(Day).

## Existing protocol basis

The four-byte controller-local timestamp decoder is reused unchanged from v0.5.4 OP93/OP94 validation. No new public-document claim is required for the OP64 scale: the `0.1 kWh/raw` mapping is promoted from controlled local differential evidence and remains documented as confirmed on the reference installation rather than claimed universal across all Hisense models.
