# Control, transport and safety model

## 1. Scope of virtualization

`hnet2mqtt` virtualizes the **Hi-Mit remote roles**, not the physical heat-pump IDU/ODU. The observed normal IDU↔ODU exchanges, including `0xF0`, are listened to but not synthesized by default.

On the reference installation:

```text
System remote  0x29  <->  System Controller 0x49
AUX remote     0x2F  <->  AUX Controller    0x79
```

The physical Hi-Mit must remain disconnected while the virtual remote owns the same ACK roles unless coexistence is explicitly tested.

## 2. Why firmware-local ACK is required

Controller data frames require a prompt ACK. Tests with the physical Hi-Mit removed showed:

- representative physical Hi-Mit System ACK: roughly 2 ms;
- historical AUX capture median: roughly 3.5 ms;
- working local firmware ACK: roughly 4–5 ms;
- MQTT/Python ACK path: roughly 50–64 ms, too slow and followed by retransmission.

Therefore the timing-critical ACK is generated in the P1P2Monitor/ATmega firmware, while Python owns higher-level sequencing and semantic state.

Validated local rules on the reference installation:

```text
0x49 data -> local 29 06
0x79 data -> local 2F 06
```

These are installation-tested rules, not claimed universal H-NET addressing rules.

### 2.1 Retransmission storm when the local ACK is missing (Hi-Therma Split, 2026-12)

On a second installation (Hi-Therma Split 8 kW, no Hi-Mit) a single manual `29 00 09 CA A0 01 01 61` status request
was sent with the firmware ACK enabled (`L5`), and the bridge was set back to `L0` straight after the reply chain.
The System Controller then kept retransmitting unacknowledged frames at about 9 to 11 frames per second:

- 2026-12-12 21:39 to 22:15: OP61, then OP63, then OP66 (36 minutes);
- after one quiet interval it restarted at the next state change (start of a heating run) and ran from
  2026-12-12 22:39 to 2026-12-13 09:14 (about 640 frames per minute, OP63 and OP66).

Heat-pump operation was not affected (hourly runs, no alarm on the controller), but the bus was busy for hours and the
capture grew to about 1 GB per day. Re-enabling `L5` stopped it within one frame: the pending frames received `29 06`
and the bus went quiet. Interpretation: once 0x29 has been used, the System Controller treats it as a registered
remote and pushes state changes to it; without a prompt ACK it retransmits forever. Practical rules:

- after any request as 0x29 or 0x2F, keep the firmware ACK enabled permanently (do not return to `L0`);
- do not send probes before the firmware ACK has been seen working;
- a power cycle of the indoor unit probably clears the registration, but this has not been tested.

### 2.2 ACK latency tuning: P1P2Monitor `X` (allowed pause between bytes)

On the Split installation the local ACK appeared at 5 ms after the last data byte (bridge timestamp) and 20 to 31% of
the 0x49/0x79 data frames were retransmitted at least once, with occasional read errors on the colliding retries.
In the P1P2MQTT library a received packet is only handed to P1P2Monitor after a pause of `ALLOW_PAUSE_BETWEEN_BYTES`
bit times (20 for H_SERIES, chosen for H-link2 devices that pause between bytes). This end-of-packet detection is the
largest part of the delay. It can be changed at runtime with the P1P2Monitor command `X<n>` (stored in EEPROM):

| `X` | data frames | retransmitted | local ACK | IDU/ODU frame errors | fragmented frames |
|---|---|---|---|---|---|
| 20 (default) | 36 | 11 (31%) | 5 ms (32x), 4 ms (4x) | 0 | 0 |
| 12 | 19 | 0 (0%) | 4 ms (19x) | 0 | 0 |
| 8 | 16 | 0 (0%) | 4 ms (12x), 3 ms (4x) | 0 | 0 |

15 minutes per setting, hnet2mqtt as virtual Hi-Mit with AUX polling every 60 s. The installation runs at `X12`
since 2026-12-13 with no retransmissions (447 AUX replies for 447 requests in one day). Too low a value would split
packets; check for XOR errors and fragments on IDU/ODU frames when lowering it.

## 3. Bridge echoes and self-origin tracking

P1P2MQTT reports locally written frames back on the raw RX topic. A capture found local echoes delayed by more than five seconds. Consequently, simple “ignore the next matching frame” logic is insufficient.

The decoder uses two concepts:

1. **short consuming echo matcher** — measures TX→echo latency;
2. **longer non-consuming self-origin ledger** — prevents any recent exact locally emitted frame from becoming physical-remote evidence or authoritative state, even after the latency matcher has been consumed.

Default self-origin window in v0.5.4+ is 60 seconds.

## 4. Transaction invariant

The fundamental control rule is:

```text
command intent != ACK != confirmed state
```

An ACK means only that the transport/controller accepted or received a frame. A state-changing command is successful only after an authoritative subsequent System Controller observation matches the requested target.

The safe sequence is:

```text
request fresh full status
wait for supplemental reply chain to settle
lock
send Remote Command preserving unrelated observed state
receive transport ACK
wait for OP61/OP63 target observation
unlock using freshest observed state
verify unlocked state
```

If the requested target is never observed, the daemon does not claim success. Fail-safe unlock is built from the freshest real observation, not from the unconfirmed requested payload.

## 5. State-preservation guard

Remote Command does not have fully decoded representations for every possible System state. To avoid clearing unknown active features, normal state-changing writes are blocked when the decoder observes state it cannot safely preserve, including:

- non-zero unmapped System parameters introduced in the extended OP61/OP63 range;
- non-zero room ECO state without a verified write representation;
- Auto Heat ON, because its safe Remote Command representation is not mapped.

This guard does not prevent fail-safe lock release.

## 6. Installation profile and absent services

A service may be:

- explicitly present;
- explicitly absent;
- `auto`/unknown until positive evidence appears.

Silence never proves absence. Commands targeting an explicitly absent service are rejected. Home Assistant discovery removes explicitly absent services with retained tombstones.

## 7. Controls intentionally not implemented

As of v0.5.5 no synthetic write is implemented for:

- Quiet OP90;
- Night OP90;
- Auto Heat;
- Holiday;
- panel Locking;
- DHW Boost.

Observed read-only state is preferable to speculative writes.
