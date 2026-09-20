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
