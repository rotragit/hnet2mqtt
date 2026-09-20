# v0.5.5 full-day validation — 2026-09-19

Source capture: `hnet_20260919_full.log.gz`, extracted from the independent 48 h raw bridge capture.

Coverage:

```text
2026-09-19 00:00:00 .. 23:59:57
58,312 raw H-NET/P1P2 lines
```

The capture is independent from the decoder process because it subscribes directly to `P1P2/R/P1P2MQTT/bridge0`.

## 1. IDU parameter 0x0A over the complete day

Using the sparse IDU `(parameter_id,value)` stream and a piecewise-constant integration with the current candidate scale `0.05 kW/raw`, six production segments are visible:

| # | 0x0A non-zero interval | Duration | `0x0A * 0.05` energy |
|---|---|---:|---:|
| 1 | 05:20:15–06:20:12 | 59.95 min | 5.384 kWh |
| 2 | 11:28:54–11:38:56 | 10.03 min | 0.908 kWh |
| 3 | 11:41:56–12:41:52 | 59.93 min | 5.403 kWh |
| 4 | 15:36:07–16:36:03 | 59.93 min | 5.453 kWh |
| 5 | 19:47:15–19:57:17 | 10.03 min | 0.905 kWh |
| 6 | 20:00:17–21:00:14 | 59.95 min | 5.352 kWh |

Total candidate thermal energy:

```text
23.405 kWh
```

This exactly reproduces the earlier partial-capture result: through 19:39 the same integration gives `17.148 kWh`.

## 2. Wired-panel daily history is not yet a trustworthy calendar reference

The wired panel has displayed mutually incompatible values for fixed date labels across observations. In particular, earlier screenshots already showed non-zero future-dated 09/19 and 09/20 bars; later the 09/19 Output value was 17.0 kWh; after day completion the same 09/19 label showed 24.9 kWh. The 09/20 value also changed instead of behaving as a monotonic fixed-date counter.

Because the panel is on a different bus and its historical slots may have been affected by an incorrect controller clock/date or history re-indexing, a panel date label must not currently be used as a ground-truth time window.

The full-day `0x0A * 0.05` result (23.405 kWh) is 1.495 kWh below the later 24.9 kWh panel value, but that difference cannot yet be interpreted as a scale error.

## 3. Post-run circulation after 0x0A returns to zero

Each production segment is followed by approximately 2–3.4 minutes during which AUX flow remains non-zero although `0x0A` has already returned to zero:

| # | `0x0A` -> 0 | flow -> 0 | post-run |
|---|---|---|---:|
| 1 | 06:20:12 | 06:22:27 | 2.25 min |
| 2 | 11:38:56 | 11:40:57 | 2.02 min |
| 3 | 12:41:52 | 12:45:15 | 3.38 min |
| 4 | 16:36:03 | 16:38:22 | 2.32 min |
| 5 | 19:57:17 | 19:59:18 | 2.02 min |
| 6 | 21:00:14 | 21:02:40 | 2.43 min |

Total post-run circulation: about **14.42 minutes**.

As an exploratory calculation only, using the still-unconfirmed flow conversion `water_flow_raw * 0.1 m3/h` together with sparse water inlet/outlet temperatures gives about **1.383 kWh** of hydraulic energy during those post-run tails. Adding that to the 0x0A candidate gives about **24.788 kWh**, numerically close to the panel's later 24.9 kWh value.

This is **not proof** because the flow conversion is not confirmed and the panel's historical date slots are demonstrably unstable. It does, however, identify post-run heat transfer as a concrete quantity that must be tested before interpreting `0x0A` as complete delivered thermal energy.

## 4. Electrical side over the complete day

The complete-day OP94 sum is:

```text
OP94 raw sum = 6439 Wh = 6.439 kWh
```

AUX flow is non-zero for about **4.568 h**. The 0x0A/compressor-active intervals total about **4.331 h**. Using the current AHZ-044 residual profile:

```text
OP94                         6.4390 kWh
circulation state @ 99 W     0.4522 kWh
fan fallback @ 82 W          0.3551 kWh
standby @ 8 W                0.1555 kWh
---------------------------------------
corrected electrical         7.4018 kWh
```

This is consistent with the shape and end-of-day level of the independent meter graph, but the exact external-meter day total should be captured numerically before declaring a full-day validation point.

## 5. System-state observations

Across the day, the main decoded System parameters remain unchanged apart from pump/target-reached activity: `mode_raw=0x40`, `cycle_mode_raw=0x10`, Cycle1 setpoint 38, DHW setpoint 55, DHW status enabled. No decoded configuration/service transition distinguishes the evening production pair from the earlier cycles.

Therefore there is currently no evidence that the evening 0x0A behavior should use a different fixed scale merely because of a different decoded operating service.

## 6. Conclusions

- The full-day raw capture confirms that the `0x0A` integrator itself is behaving consistently; the earlier 17.148 kWh partial result was not an integration bug.
- `0x0A * 0.05` must remain a **candidate**, not be promoted based on panel history.
- The wired panel's date-labelled daily history is currently unsuitable as the sole ground truth until a clean clock-stable day is observed from midnight to midnight.
- Post-run heat while `0x0A=0` is a new high-priority thermal-accounting hypothesis.
- The corrected electrical model remains independently promising and should be validated against exact numeric daily external-meter totals.
