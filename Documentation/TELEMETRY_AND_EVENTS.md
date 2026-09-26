# Telemetry, sparse events and freshness

## 1. Why multiple telemetry paths matter

The Hisense system reports the same physical subsystem through several paths with very different cadence. A value can be correctly decoded yet unsuitable for control or energy integration if it is too old.

The reference installation has shown:

- System OP61/OP63 — operational state and incremental changes;
- AUX OP6C — approximately 12-second actively polled hydraulic/DHW status;
- IDU full telemetry — historically as sparse as roughly hourly;
- IDU sparse parameter/value events — much fresher event-driven temperatures/output;
- ODU F2 — compressor/refrigerant telemetry;
- ODU sparse parameter events — higher-cadence selected changes;
- OP93/OP94 — approximately five-minute electrical-energy-estimation exchange;
- OP64 — approximately 30-minute native thermal Output-energy buckets.

Every value should therefore be interpreted together with its source and freshness.

## 2. IDU sparse parameter/value stream

The variable-length IDU event payload consists of repeated one-byte pairs:

```text
parameter_id, value, parameter_id, value, ...
```

There is no observed per-record variable-width value in the current corpus.

Validated mappings from synchronized controller screenshots and bus captures:

| Parameter | Publication | Meaning |
|---:|---|---|
| `0x05` | `gas_temperature` | IDU gas temperature |
| `0x07` | `liquid_temperature` | IDU liquid temperature |
| `0x06` | `dhw_temperature` | DHW tank temperature (confirmed) |
| `0x08` | `phex_out_temperature` | PHEX outlet temperature (confirmed) |
| `0x09` | `water_inlet_temperature` | water inlet |
| `0x0A` | `thermal_output_0a_raw` | native thermal-output candidate |

Every observed parameter is also retained as `event_param_XX_raw` so unknown IDs remain available for later correlation.

### Important consequence

The event stream solves the earlier problem where the full IDU telemetry path updated too slowly for meaningful instantaneous Tin/Tout. v0.5.5 promotes event `08/09` to the live water temperatures.

## 3. ODU sparse events

The ODU event stream uses the same pair structure.

Current mappings:

| Parameter | Meaning | Evidence |
|---:|---|---|
| `0x0F` | liquid-temperature counterpart | strong correlation with F2 candidate field |
| `0x11` | compressor frequency | near-direct match to F2 frequency across the long capture |

`0x11` is useful because it changes at higher cadence than F2 and is therefore used as the live compressor-frequency value.

Unknown ODU event IDs are preserved. This is especially important for the search for **outdoor fan step/RPM/FG feedback**.

## 4. ODU F2

Correct 28-byte layout used by the decoder:

```text
f[9]   outdoor_temperature
f[11]  evap_gas_temperature
f[13]  discharge_temperature
f[15]  field15_raw  # former IDU-liquid candidate withdrawn
f[17]  compressor_frequency_hz
f[18]  compressor_current_a
f[19]  evo_percent
```

For the 36-byte form, corresponding positions are:

```text
f[17], f[19], f[21], f[23], f[25], f[26], f[27]
```

No F2 field is currently called electrical power or energy.

## 5. AUX OP6C

AUX status is actively polled around every 12 seconds in Hi-Mit-less mode.

Useful fields:

- byte 35 — DHW temperature;
- byte 38 — WP1 input PWM command;
- byte 40 — water-flow-related raw quantity.

### WP1 command

The Hisense EC WP1 semantics are non-intuitive:

```text
< 5%    maximum-speed region
5..60%  speed decreases max -> min
100%    standby
```

Observed reference behavior matches this: value `5` during circulation and `100` around standby/stop.

### Flow

The field definitely follows water circulation and reaches zero when circulation stops, but direct L/min is disproved. It is therefore safe to use `flow_raw > 0` as a circulation-state discriminator; the precise engineering conversion remains candidate.


## 6. Native OP64 Output buckets

System Controller OP64 is a slower energy-statistics stream, separate from live IDU/ODU telemetry. On the reference installation it recurs at about 30-minute cadence, carries the packed controller-local date/time at `frame[8:12]`, and uses `frame[16]` as a thermal Output bucket in `0.1 kWh/raw`.

Identical retransmissions occur and must not be counted twice. v0.5.6 therefore persists controller-timestamped bucket identity and aggregates by the controller's encoded date.

## 7. Freshness rules

Freshness is part of the semantic contract. In particular:

- retained MQTT observations are cleared at process startup;
- source-specific ages are published;
- Home Assistant availability can depend on source freshness;
- stale IDU temperatures must not drive heating/cooling inference or delta-T energy integration;
- OP94 has its own freshness because receiving OP94 must not make unrelated F2 telemetry appear fresh.

## 8. Event-driven state after restart

Some features are only observed when an event occurs. Quiet/Night OP90 is the clearest example: after restart their state remains unknown until a new OP90 frame is seen. The decoder intentionally does not treat an old retained value as current.


## v0.5.7 note

IDU OP9F `f[20]` and AUX OP6C `f[40]` are the same coarse WATER FLOW quantity. Publish raw as canonical and `raw * 0.1 m3/h` only as `water_flow_m3h_approx`. ODU sparse `0x0F` is raw-only after withdrawal of the linked F2 liquid-temperature label.
