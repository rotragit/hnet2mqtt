# v0.5.2 OP93/OP94 evidence summary

Reference capture: hnet2mqtt v0.5.1, 2026-09-12/13.

Focused analysis results:

- OP93 raw requests: 276
- OP94 raw replies: 276
- every observed OP94 had an OP93 in the preceding 2 seconds
- normal cadence: about 299.6-299.7 s
- one observed ~599 s OP94-to-OP94 gap contained an intermediate OP93 with no
  OP94 reply; therefore the next OP94 must not be treated as a 10-minute bucket
- OP94 remains zero through long compressor-idle periods even though OP93/OP94
  polling continues

Correlation for active `op94_value_raw > 0` samples:

    compressor frequency instantaneous    0.6986
    compressor current instantaneous      0.8454
    frequency*current instantaneous       0.8871
    compressor frequency mean 5 min       0.9368
    compressor current mean 5 min         0.9950
    frequency*current mean 5 min          0.9820

Start/stop transitions also show the raw value lagging the instantaneous ODU
state exactly as a preceding-window quantity should. This supports v0.5.2's
paired-window model and argues strongly against interpreting OP94 as an
instantaneous value.

Independent whole-unit electricity-meter comparisons support the engineering
candidate `1 raw ~= 1 Wh` for the interval. Because Hisense/Alessio documentation
does not publish an OP94 field definition with physical units, v0.5.2 keeps Wh
and average-W names explicitly marked `candidate` and always preserves the raw
value.
