#!/usr/bin/env python3
"""Offline self-test for hnet2mqtt v0.5.7. Does not connect to MQTT."""
from types import SimpleNamespace
from pathlib import Path
import copy
import json
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# The offline self-test exercises no MQTT I/O.  Provide a tiny import stub if
# paho-mqtt is not installed in the interpreter running this test.
try:
    import paho.mqtt.client  # type: ignore  # noqa: F401
except ModuleNotFoundError:
    import types
    paho = types.ModuleType("paho")
    paho_mqtt = types.ModuleType("paho.mqtt")
    paho_client = types.ModuleType("paho.mqtt.client")
    class _DummyClient:
        pass
    class _DummyCallbackAPIVersion:
        VERSION2 = 2
    paho_client.Client = _DummyClient
    paho_client.CallbackAPIVersion = _DummyCallbackAPIVersion
    paho.mqtt = paho_mqtt
    paho_mqtt.client = paho_client
    sys.modules["paho"] = paho
    sys.modules["paho.mqtt"] = paho_mqtt
    sys.modules["paho.mqtt.client"] = paho_client

from hnet2mqtt import (  # noqa: E402
    CaptureRecorder,
    ProtocolEngine,
    frame_hex,
    load_yaml,
    parse_raw_payload,
    valid_hseries_frame,
    with_hseries_checksum,
)
def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def main():
    cfg = load_yaml(str(HERE / "config.example.yml"))
    # Self-test fixture mirrors the reference installation where Pool is absent;
    # the public example config itself intentionally keeps all services on auto.
    cfg.setdefault("installation", {}).setdefault("services", {})["pool"] = False
    cfg.setdefault("energy", {})["persist_state"] = False
    cfg["energy"].setdefault("native_output", {})["persist_state"] = False
    # Engine tests do not create capture files. CaptureRecorder is tested separately below.
    cfg.setdefault("capture", {})["enabled"] = False
    cfg.setdefault("controller_profile_cache", {})["enabled"] = False
    cli = SimpleNamespace(
        remote_system_src=None,
        system_controller_src=None,
        passive_seconds=None,
        force_virtual_remote=False,
        no_virtual_remote=True,
        no_active_probe=True,
        dry_run=True,
        broker=None,
        port=None,
        log_level=None,
    )
    # Internal capture: append-only NDJSON with the expected core fields.
    with tempfile.TemporaryDirectory() as td:
        rec = CaptureRecorder({
            "enabled": True,
            "directory": td,
            "file_prefix": "selftest_capture",
            "timezone": "Europe/Rome",
            "flush_each_event": True,
            "fsync_interval_seconds": 0,
        }, td, __import__("logging").getLogger("capture_selftest"))
        rec.write("raw_rx", topic="P1P2/R/test", payload="2906", frame_hex="2906", parsed=True, valid=True)
        rec.write("mqtt_publish", topic="hisense_hnet/state/test", payload="ON", qos=0, retain=True)
        status_doc = rec.status()
        capture_path = Path(status_doc["current_file"])
        rec.close()
        check(capture_path.exists(), "capture file was not created")
        rows = [json.loads(line) for line in capture_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        check([r["kind"] for r in rows] == ["raw_rx", "mqtt_publish"], "capture event kinds")
        check(all(r.get("app_version") == "0.5.7" for r in rows), "capture app version")

    e = ProtocolEngine(cfg, cli)
    check(e.service_presence("pool") is False, "current installation must configure Pool absent")
    check(e.remote_cycle_enable_raw is None, "selftest should start without a physical POOL shadow")

    # Known System Controller status from the current installation, DHW OFF.
    status_hex = "49003001010100613E0040032814371800000016161616161616160000000080000000000000000000000000000000BE"
    status = parse_raw_payload(status_hex)
    check(status is not None and valid_hseries_frame(status), "known status frame invalid")
    changed = e.state.apply_status(status)
    check(e.state.values["mode"] == "HEAT", "mode decode")
    check(e.state.values["cycle1_setpoint"] == 40, "C1 setpoint")
    check(e.state.values["cycle2_setpoint"] == 20, "C2 setpoint")
    check(e.state.values["dhw_setpoint"] == 55, "DHW setpoint")
    check(e.state.values["controller_locked"] is False, "lock must be off in baseline status")
    # v0.5.5 retains all OP61 parameters through ID 37 and exposes the verified
    # Cycle 1/2 Water ECO read-only flags without inventing tail semantics.
    for param_id in range(23, 38):
        check(e.state.values[f"param_{param_id}_raw"] == 0, f"OP61 p{param_id} raw missing")
    check(e.state.values["cycle1_water_eco_enabled"] is True, "C1 water ECO bit decode")
    check(e.state.values["cycle2_water_eco_enabled"] is True, "C2 water ECO bit decode")
    check(e.state.values["auto_heat_enabled"] is False, "Auto Heat baseline must be OFF")

    # Controlled 2026-09-18 Auto Heat ON/OFF test: OP63 parameter 22 bit 0x08.
    auto_heat_on = parse_raw_payload("49000C01010100633E1688CE")
    auto_heat_off = parse_raw_payload("49000C01010100633E1680C6")
    check(auto_heat_on and valid_hseries_frame(auto_heat_on), "Auto Heat ON update invalid")
    check(auto_heat_off and valid_hseries_frame(auto_heat_off), "Auto Heat OFF update invalid")
    e.state.apply_parameter_update(auto_heat_on)
    check(e.state.values["auto_heat_enabled"] is True, "Auto Heat ON bit decode")
    check("auto_heat_enabled=ON" in e._control_preservation_guard_reasons(), "Auto Heat did not activate preservation guard")
    e.state.apply_parameter_update(auto_heat_off)
    check(e.state.values["auto_heat_enabled"] is False, "Auto Heat OFF bit decode")

    # Controlled Favourite menu captures. OP90 carries full Quiet/Night state:
    # Quiet uses byte 10 = 0x07, Night uses byte 9 = 0x4B; all-zero means both OFF.
    quiet_on = parse_raw_payload("19000F010101009000000700000099")
    night_on = parse_raw_payload("19000F0101010090004B00000000D5")
    features_off = parse_raw_payload("19000F01010100900000000000009E")
    for sample in (quiet_on, night_on, features_off):
        check(sample and valid_hseries_frame(sample) and e._is_idu_feature_update(sample), "OP90 Favourite sample invalid")
    q_changed = e.state.apply_idu_feature_update(quiet_on)
    check(e.state.values["quiet_mode_enabled"] is True and e.state.values["night_mode_enabled"] is False, "Quiet Mode decode")
    check(e.state.values["quiet_mode_raw"] == 0x07, "Quiet Mode raw byte")
    e.state.apply_idu_feature_update(features_off)
    n_changed = e.state.apply_idu_feature_update(night_on)
    check(e.state.values["night_mode_enabled"] is True and e.state.values["quiet_mode_enabled"] is False, "Night Mode decode")
    check(e.state.values["night_mode_raw"] == 0x4B, "Night Mode raw byte")
    e.state.apply_idu_feature_update(features_off)
    check(e.state.values["quiet_mode_enabled"] is False and e.state.values["night_mode_enabled"] is False, "Favourite OFF decode")

    # Synthetic full status with p23 non-zero proves that the formerly discarded
    # tail is stored and activates the conservative Remote Command guard.
    ext_status = list(status)
    ext_status[32] = 0x80  # parameter 23 = frame[9+23]
    ext_status = with_hseries_checksum(ext_status[:-1])
    e.state.apply_status(ext_status)
    check(e.state.values["param_23_raw"] == 0x80, "OP61 p23 raw decode")
    guard = e._control_preservation_guard_reasons()
    check("p23=0x80" in guard, "p23 did not activate preservation guard")

    # OP63 IDs outside the full OP61 range must still be captured as raw event
    # evidence, e.g. a future Night/Quiet/Boost/OTC mapping candidate.
    ext_update = with_hseries_checksum([0x49, 0x00, 0x0C, 0x01, 0x01, 0x01, 0x00, 0x63, 0x3E, 83, 5])
    check(valid_hseries_frame(ext_update), "synthetic extended OP63 invalid")
    e.state.apply_parameter_update(ext_update)
    check(e.state.values["param_83_raw"] == 5, "extended OP63 raw parameter missing")
    check("p83=0x05" in e._control_preservation_guard_reasons(), "p83 did not activate preservation guard")
    raw_publishes = []
    e.publish = lambda topic, payload, retain=None, force=False: raw_publishes.append((topic, str(payload), retain))  # type: ignore[method-assign]
    e.publish_state({"param_83_raw": 5}, full=False)
    p83_msgs = [x for x in raw_publishes if x[0].endswith("/state/param_83_raw")]
    check(p83_msgs and p83_msgs[-1][2] is False, "OP63 parameter >37 must be non-retained")

    # Restore the verified baseline before existing command regressions.
    e = ProtocolEngine(cfg, cli)
    changed = e.state.apply_status(status)

    # Locked DHW ON command exactly matches the experimentally successful frame.
    locked = e.build_remote_command({"dhw_enabled": True}, lock_on=True)
    locked_wire = with_hseries_checksum(locked)
    expected_on = "290030CAA001016B3E1F40FF2814371804001616161616161616000000000000000000000000000000000000000000B8"
    check(frame_hex(locked_wire) == expected_on, "locked DHW ON frame mismatch")

    # Unlock frame exactly matches the experimentally successful lock-release frame.
    unlocked = e.build_remote_command({}, lock_on=False)
    unlocked_wire = with_hseries_checksum(unlocked)
    expected_unlock = "290030CAA001016B3E00400028143718000016161616161616160000000000000000000000000000000000000000005C"
    check(frame_hex(unlocked_wire) == expected_unlock, "unlock frame mismatch")

    # The guard applies to a bus write, not to build_remote_command itself; the
    # latter remains deterministic for transaction fail-safe unlock handling.
    e.state.values["param_23_raw"] = 1
    try:
        e._assert_control_preservation_safe(e.state.snapshot())
        raise AssertionError("preservation guard did not block p23=1")
    except RuntimeError as exc:
        check("p23=0x01" in str(exc), "preservation guard error lacks raw parameter detail")
    e.state.values["param_23_raw"] = 0

    # Verified parameter updates for remote lock ON/OFF.
    lock_on = parse_raw_payload("49000E01010100633E001F09FFBB")
    lock_off = parse_raw_payload("49000E01010100633E000009005B")
    check(lock_on and valid_hseries_frame(lock_on), "lock-on update invalid")
    check(lock_off and valid_hseries_frame(lock_off), "lock-off update invalid")
    e.state.apply_parameter_update(lock_on)
    check(e.state.values["controller_locked"] is True, "lock-on not derived")
    e.state.apply_parameter_update(lock_off)
    check(e.state.values["controller_locked"] is False, "lock-off not derived")

    # OP60/OP65 profile frames: keep raw evidence and decode topology/limits.
    op65 = parse_raw_payload("4900290101010065102010201020102010201020102010200C1614370C16143728371821000000006B")
    op60 = parse_raw_payload("49002B01010100603E00004977B9830900001024400000100000000000000000000000000000000000001D")
    check(op65 and valid_hseries_frame(op65) and e._is_system_supplemental(op65), "OP65 supplemental sample")
    check(op60 and valid_hseries_frame(op60) and e._is_system_supplemental(op60), "OP60 supplemental sample")
    e._decode_system_supplemental(op65, persist=False)
    e._decode_system_supplemental(op65, persist=False)
    e._decode_system_supplemental(op60, persist=False)
    check(e.telemetry["system"]["op65_seen_count"] == 2, "OP65 seen counter")
    check(e.telemetry["system"]["op60_seen_count"] == 1, "OP60 seen counter")
    check(e.telemetry["system"]["last_opcode_raw"] == 0x60, "supplemental last opcode")
    check(e.controller_configuration["service_flags_raw"] == 0x24, "OP60 service flags")
    check(e.controller_configuration["cycle_flags_raw"] == 0x40, "OP60 cycle flags")
    check(e.service_presence("cycle1") is True, "OP60 should prove C1 present on current capture")
    check(e.service_presence("cycle2") is False, "OP60 should decode C2 absent")
    check(e.service_presence("dhw") is True, "OP60 should decode DHW present")
    check(e.service_presence("pool") is False, "OP60 should decode Pool absent")
    check(e.controller_limits["cycle1"]["heat"]["min"] == 20, "OP65 C1 HEAT min")
    check(e.controller_limits["cycle1"]["heat"]["max"] == 55, "OP65 C1 HEAT max")
    check(e.controller_limits["cycle2"]["heat"]["min"] == 20, "OP65 C2 HEAT min")
    check(e.controller_limits["cycle2"]["heat"]["max"] == 55, "OP65 C2 HEAT max")
    e.state.values["mode"] = "HEAT"
    c1_lim = e._effective_control_limit("cycle1_setpoint")
    check(c1_lim and c1_lim["min"] == 20 and c1_lim["max"] == 55, "learned C1 HEAT control limits")

    # Firmware-local ACKs are visible on the bridge raw topic, but must not be
    # interpreted as proof that the physical Hi-Mit is still connected.
    cfg.setdefault("virtual_remote", {})["firmware_auto_ack"] = True
    cfg.setdefault("virtual_remote", {})["firmware_auto_ack_aux"] = True
    e.physical_remote_last_seen = 0.0
    ack_now = time.monotonic()
    e.pending_response_for_remote = ("system", 0x49, ack_now - 0.01, 0x61)
    e._learn_from_ack(0x29, ack_now)
    check(e.firmware_auto_ack_seen_count == 1, "firmware auto-ACK classification")
    check(e.physical_remote_last_seen == 0.0, "firmware ACK falsely marked physical Hi-Mit present")
    ack_sends = []
    e.virtual_remote_active = True
    e.send_ack = lambda: ack_sends.append(True)  # type: ignore[method-assign]
    e._maybe_ack_controller_frame(0x49)
    check(not ack_sends, "software ACK sent while firmware_auto_ack=true")

    # AUX controller (documented role 242, current installation 0x79).
    aux = parse_raw_payload("790030010101016C3E0020818100000000000000000000000000000000283C3214181936810064030080000004000025")
    check(aux and valid_hseries_frame(aux), "AUX sample invalid")
    check(e._is_aux_status(aux), "AUX signature")
    e._decode_aux_status(aux)
    check(e.telemetry["aux"]["water_temperature"] == 32, "AUX water temperature")
    check(e.telemetry["aux"]["dhw_temperature"] == 54, "AUX DHW temperature")
    check(e.telemetry["aux"]["water_setpoint_heat"] == 40, "AUX heat setpoint")

    # v0.5.5 correction: AUX f[40] is flow-related but is not literal L/min.
    # Controlled comparison with the wired controller showed raw 14 while the
    # panel displayed roughly 1.391..1.410 m3/h.
    aux_cycle1 = parse_raw_payload("790030010101016C3E0018818100000000000000000000000000000000263C3214181735810005030E001002040000E3")
    check(aux_cycle1 and valid_hseries_frame(aux_cycle1), "Cycle1 AUX sample invalid")
    e._decode_aux_status(aux_cycle1)
    check(e.telemetry["aux"]["water_flow_raw"] == 14, "Cycle1 AUX water flow raw")
    check(abs(float(e.telemetry["aux"]["water_flow_m3h_approx"]) - 1.4) < 1e-9, "Cycle1 AUX flow candidate")
    check("water_flow_l_min" not in e.telemetry["aux"], "withdrawn AUX direct-L/min field still decoded")
    check("water_pump_speed_raw" not in e.telemetry["aux"], "removed AUX pump alias still decoded")
    check(e.telemetry["aux"]["wp1_pwm_command_percent"] == 5, "Cycle1 WP1 PWM command")
    check(e.telemetry["aux"]["unknown2"] == 16, "Cycle1 AUX unknown2")

    # Exact physical Hi-Mit AUX request and firmware-local AUX ACK path.
    aux_requests = []
    e.send_raw = lambda payload, reason="": aux_requests.append((list(payload), reason))  # type: ignore[method-assign]
    e.send_aux_status_request()
    check(aux_requests, "AUX status request not emitted")
    aux_request_wire = with_hseries_checksum(aux_requests[-1][0])
    check(frame_hex(aux_request_wire) == "2F000ACAA001016C000C", "AUX request frame mismatch")
    e.physical_remote_last_seen = 0.0
    e.handle_frame(aux)
    check(e.pending_response_for_remote is not None, "AUX response ACK expectation missing")
    e.handle_frame([0x2F, 0x06])
    check(e.firmware_auto_ack_aux_seen_count == 1, "firmware-local AUX ACK classification")
    check(e.physical_remote_last_seen == 0.0, "firmware AUX ACK falsely marked physical Hi-Mit")

    # A non-local physical 0x2F query must inhibit virtual takeover. A local
    # echo of the same query is consumed before presence detection.
    physical_aux_now = time.monotonic()
    log_disabled = e.log.disabled
    e.log.disabled = True
    e.handle_frame(aux_request_wire)
    e.log.disabled = log_disabled
    check(e.physical_remote_last_seen > 0.0, "physical AUX remote request not detected")
    e.physical_remote_last_seen = 0.0
    e.tx_echoes.append((frame_hex(aux_request_wire), time.monotonic()))
    e.handle_frame(aux_request_wire)
    check(e.physical_remote_last_seen == 0.0, "local AUX poll echo marked physical Hi-Mit")

    # Observation-driven Discovery must not expose an unknown AUX field, but
    # must publish it as soon as a valid AUX status has been decoded.
    class _DiscoveryClient:
        def __init__(self):
            self.messages = []
        def publish(self, topic, payload, qos=0, retain=False):
            self.messages.append((topic, str(payload), qos, retain))
            return None
    discovery_engine = ProtocolEngine(cfg, cli)
    discovery_engine.client = _DiscoveryClient()
    discovery_engine.publish_discovery()
    dhw_discovery_topic = "homeassistant/sensor/hisense_hnet/aux_dhw_temperature/config"
    before = [m for m in discovery_engine.client.messages if m[0] == dhw_discovery_topic]
    check(before and before[-1][1] == "", "unobserved AUX temperature was discovered")
    discovery_engine._decode_aux_status(aux)
    after = [m for m in discovery_engine.client.messages if m[0] == dhw_discovery_topic]
    check(after and after[-1][1].startswith("{"), "observed AUX temperature was not discovered")

    # Periodic AUX polling is gated by the explicit firmware safety flag.
    tick_cli = SimpleNamespace(**vars(cli))
    tick_cli.no_active_probe = False
    tick_cli.no_virtual_remote = False
    tick_cli.force_virtual_remote = True
    tick_cfg = copy.deepcopy(cfg)
    tick_cfg["virtual_remote"].update({
        "enabled": True,
        "aux_poll_enabled": True,
        "aux_poll_interval": 12.0,
        "firmware_auto_ack_aux": True,
    })
    tick_engine = ProtocolEngine(tick_cfg, tick_cli)
    tick_engine.client = _DiscoveryClient()
    tick_now = time.monotonic()
    tick_engine.connected_at = tick_now
    tick_engine.passive_deadline = 0.0
    tick_engine.virtual_takeover_allowed_at = 0.0
    tick_engine.state.last_status_at = tick_now
    tick_engine.last_keepalive_at = tick_now
    tick_engine.last_periodic_status_at = tick_now
    tick_engine.last_aux_poll_at = tick_now - 13.0
    tick_sent = []
    tick_engine.send_raw = lambda payload, reason="": tick_sent.append((list(payload), reason))  # type: ignore[method-assign]
    tick_engine.tick()
    check(tick_sent and tick_sent[-1][1] == "aux_status_request", "safe periodic AUX poll not scheduled")

    # A completed control transaction remains available for diagnostics. It
    # must not permanently block AUX polling; only a running transaction may.
    tick_sent.clear()
    tick_engine.transaction = SimpleNamespace(result="success")
    tick_engine.last_tx_at = time.monotonic() - 2.0
    tick_engine.last_keepalive_at = time.monotonic()
    tick_engine.last_periodic_status_at = time.monotonic()
    tick_engine.last_aux_poll_at = time.monotonic() - 13.0
    tick_engine.tick()
    check(tick_sent and tick_sent[-1][1] == "aux_status_request", "completed transaction blocked AUX polling")

    unsafe_cfg = copy.deepcopy(tick_cfg)
    unsafe_cfg["virtual_remote"]["firmware_auto_ack_aux"] = False
    unsafe_engine = ProtocolEngine(unsafe_cfg, tick_cli)
    unsafe_engine.client = _DiscoveryClient()
    unsafe_engine.connected_at = tick_now
    unsafe_engine.virtual_takeover_allowed_at = 0.0
    unsafe_engine.state.last_status_at = tick_now
    unsafe_engine.last_keepalive_at = tick_now
    unsafe_engine.last_periodic_status_at = tick_now
    unsafe_engine.last_aux_poll_at = tick_now - 13.0
    unsafe_sent = []
    unsafe_engine.send_raw = lambda payload, reason="": unsafe_sent.append((list(payload), reason))  # type: ignore[method-assign]
    unsafe_engine.log.disabled = True
    unsafe_engine.tick()
    check(not unsafe_sent, "unsafe AUX poll was not refused")

    # IDU current-bus samples, learned by signature rather than numeric address.
    idu32 = parse_raw_payload("190020010101009F208181283C001481191C640300000000000000002000005D")
    idu28 = parse_raw_payload("19001C01010100FF102000371820361E201E000019003E00060003E9")
    check(idu32 and valid_hseries_frame(idu32) and e._is_idu_telemetry(idu32), "IDU32 sample")
    check(idu28 and valid_hseries_frame(idu28) and e._is_idu_telemetry(idu28), "IDU28 sample")
    e._decode_idu_telemetry(idu32)
    check(e.telemetry["idu"]["water_setpoint_heat"] == 40, "IDU heat setpoint")
    check(e.telemetry["idu"]["ambient_temperature_candidate"] == 25, "IDU ambient candidate")
    check(abs(float(e.telemetry["idu"]["water_flow_m3h_approx"]) - 0.0) < 1e-9, "IDU OP9F coarse flow approximation")

    # ODU F2 mappings follow Alessio's published 28/36-byte layouts.
    odu36 = parse_raw_payload("23002401000101FF05A020000000020003198019002380139600000000000102F1D000DA")
    check(odu36 and valid_hseries_frame(odu36) and e._is_odu_telemetry(odu36), "ODU36 sample")
    e._decode_odu_telemetry(odu36)
    check(e.telemetry["odu"]["outdoor_temperature"] == 25, "ODU36 outdoor temperature")
    check(e.telemetry["odu"]["evap_gas_temperature"] == 25, "ODU36 evap gas temperature")
    check(e.telemetry["odu"]["discharge_temperature"] == 35, "ODU36 discharge temperature")
    check(e.telemetry["odu"]["field23_raw"] == 19, "ODU36 former liquid field retained raw")
    check(e.telemetry["odu"]["compressor_frequency_hz"] == 0, "ODU36 compressor frequency")
    check(e.telemetry["odu"]["compressor_current_a"] == 0, "ODU36 compressor current")
    check(e.telemetry["odu"]["evo_percent"] == 0, "ODU36 EVO")

    # Real 2026-09-10 Cycle1 sample: the old decoder wrongly exposed
    # f17/f18/f19 as neutral raw values and read current/frequency elsewhere.
    # Correct offsets give 31 Hz, 2 A and EVO 12 while the unit is heating.
    odu28_cycle1 = parse_raw_payload("23001C010001FFF20310800E0122800F641F020C00000102F1D00077")
    check(odu28_cycle1 and valid_hseries_frame(odu28_cycle1) and e._is_odu_telemetry(odu28_cycle1), "ODU28 Cycle1 sample")
    e._decode_odu_telemetry(odu28_cycle1)
    check(e.telemetry["odu"]["outdoor_temperature"] == 16, "ODU28 outdoor temperature")
    check(e.telemetry["odu"]["evap_gas_temperature"] == 14, "ODU28 evap gas temperature")
    check(e.telemetry["odu"]["discharge_temperature"] == 34, "ODU28 discharge temperature")
    check(e.telemetry["odu"]["field15_raw"] == 15, "ODU28 former liquid field retained raw")
    check(e.telemetry["odu"]["compressor_frequency_hz"] == 31, "ODU28 compressor frequency")
    check(e.telemetry["odu"]["compressor_current_a"] == 2, "ODU28 compressor current")
    check(e.telemetry["odu"]["evo_percent"] == 12, "ODU28 EVO")

    # Periodic native IDU OP93 -> ODU OP94 exchange. Capture analysis on
    # 2026-09-12/13 established that OP94 follows the preceding OP93 window,
    # not the instantaneous sample. The engineering scale 1 raw ~= 1 Wh remains
    # explicitly candidate.
    op93 = parse_raw_payload("19000D01010100939AA02E43C8")
    op94_idle = parse_raw_payload("23002B010001FF949AA02E439AA02E00009AA02D0000000000000000000000000000000000000000000014")
    check(op93 and valid_hseries_frame(op93) and e._is_idu_odu_energy_request(op93), "OP93 request sample")
    check(op94_idle and valid_hseries_frame(op94_idle) and e._is_odu_op94(op94_idle), "OP94 sample")
    clock_sample = parse_raw_payload("19000D01010100939A913160C5")
    check(clock_sample and valid_hseries_frame(clock_sample), "controller clock sample invalid")
    check(e._decode_controller_datetime(clock_sample[8:12]) == "2026-09-18T17:32", "OP93 controller date/time decode")
    op94_role_engine = ProtocolEngine(copy.deepcopy(cfg), cli)
    op94_role_engine.handle_frame(op93)
    check(op94_role_engine.addresses.get("idu_unit") == 0x19, "OP93 did not learn IDU role")
    op94_role_engine.handle_frame([0x23, 0x06])
    check(op94_role_engine.addresses.get("odu_unit") == 0x23, "OP93 ACK correlation did not learn ODU role")
    op94_role_engine.handle_frame(op94_idle)
    check(op94_role_engine.telemetry["odu"]["op94_value_raw"] == 0, "OP94 handle_frame decode")

    op94_151_payload = list(op94_idle[:-1])
    op94_151_payload[15] = 0x00
    op94_151_payload[16] = 151
    op94_151 = with_hseries_checksum(op94_151_payload)
    check(valid_hseries_frame(op94_151) and e._is_odu_op94(op94_151), "OP94 synthetic candidate sample")
    op94_t0 = 1000.0
    e.telemetry_last_seen_at["odu"] = op94_t0 - 50.0
    e._observe_idu_op93(op93, op94_t0)
    e._decode_odu_op94(op94_idle, op94_t0 + 0.07)
    ordinary_odu_seen = e.telemetry_last_seen_at["odu"]
    e._observe_idu_op93(op93, op94_t0 + 300.0)
    e._decode_odu_op94(op94_151, op94_t0 + 300.07)
    check(e.telemetry["odu"]["op94_value_raw"] == 151, "OP94 raw value decode")
    check(e.telemetry_last_seen_at["odu"] == ordinary_odu_seen, "OP94 incorrectly refreshed ordinary ODU telemetry")
    check(e.op93_seen_count == 2 and e.op94_paired_count == 2, "OP93/OP94 pairing counters")
    check(e.op94_missing_response_count == 0 and e.op94_unpaired_response_count == 0, "unexpected OP94 pairing error")
    check(e.telemetry["energy"]["electrical_energy_interval_candidate_wh"] == 151.0, "OP94 candidate Wh scale")
    check(abs(float(e.telemetry["energy"]["electrical_power_avg_candidate_w"]) - 1812.0) < 0.1, "OP94 candidate average power")
    check(e.telemetry["energy"]["op94_candidate_valid"] is True, "OP94 candidate validity")
    check(e.telemetry["energy"]["electrical_bucket_datetime"] == "2026-08-20T14:03", "OP94 bucket date/time binding")

    # Missing response detection is independent of OP94-to-OP94 elapsed time.
    miss_engine = ProtocolEngine(copy.deepcopy(cfg), cli)
    miss_engine._observe_idu_op93(op93, 2000.0)
    miss_engine._expire_op93_pending(2002.1)
    check(miss_engine.op94_missing_response_count == 1, "missing OP94 response not counted")

    # v0.5.7 native OP64 Output-energy buckets. The two controlled DHW buckets
    # 27 and 33 raw must decode as 2.7 + 3.3 = 6.0 kWh, while retransmission of
    # an identical bucket must not increment the daily total.
    op64_zero = parse_raw_payload("49002201010100649AA9330700000000000000000000000000000000000000000040")
    op64_27 = parse_raw_payload("49002201010100649AA93324000000001B0000000000000000000000000000000078")
    op64_33 = parse_raw_payload("49002201010100649AA9340700000000210000000000000000000000000000000066")
    for sample in (op64_zero, op64_27, op64_33):
        check(sample and valid_hseries_frame(sample) and e._is_system_output_energy_op64(sample), "OP64 native Output sample invalid")
    op64_publishes = []
    saved_publish = e.publish
    e.publish = lambda topic, payload, retain=None, force=False: op64_publishes.append((topic, str(payload)))  # type: ignore[method-assign]
    e._decode_system_output_energy_op64(op64_zero)
    e._decode_system_output_energy_op64(op64_27)
    e._decode_system_output_energy_op64(op64_27)  # retransmission / duplicate
    e._decode_system_output_energy_op64(op64_33)
    e.publish = saved_publish  # type: ignore[method-assign]
    native_day = e.native_output_state["days"]["2026-09-21"]
    check(abs(float(native_day["total_kwh"]) - 6.0) < 1e-9, "OP64 native daily Output total")
    check(len(native_day["buckets"]) == 3, "OP64 retransmission was double-counted")
    last_by_topic = {topic: payload for topic, payload in op64_publishes}
    check(last_by_topic[f"{e.prefix}/energy/thermal_output_interval_raw"] == "33", "OP64 raw publication")
    check(last_by_topic[f"{e.prefix}/energy/thermal_output_interval_kwh"] == "3.3", "OP64 kWh publication")
    check(last_by_topic[f"{e.prefix}/energy/thermal_output_bucket_datetime"] == "2026-09-21T20:07", "OP64 timestamp decode")
    check(last_by_topic[f"{e.prefix}/energy/thermal_output_today_from_intervals_kwh"] == "6.0", "OP64 daily Output publication")

    # v0.5.5 sparse IDU parameter/value stream: promote live temperatures and
    # preserve every raw parameter. 0x06 is DHW temperature, 0x08 PHEX outlet, and 0x0A remains raw only.
    idu_event = parse_raw_payload("1900120101010006350738083809330A647B")
    check(idu_event and valid_hseries_frame(idu_event) and e._is_idu_parameter_events(idu_event), "IDU sparse event signature")
    e._decode_idu_parameter_events(idu_event, time.monotonic())
    check(e.telemetry["idu"]["liquid_temperature"] == 56, "IDU event liquid temperature")
    check(e.telemetry["idu"]["phex_out_temperature"] == 56, "IDU event PHEX outlet")
    check(e.telemetry["idu"]["water_inlet_temperature"] == 51, "IDU event water inlet")
    check(e.telemetry["idu"]["thermal_output_0a_raw"] == 100, "IDU event 0x0A raw")
    check(e.telemetry["idu"]["dhw_temperature"] == 53, "IDU sparse DHW temperature")
    check(e.telemetry["idu"]["event_param_06_raw"] == 53, "IDU sparse parameter 06 raw preservation")
    idu_event_v57 = [0x19, 0x00, 0x12, 0x01, 0x01, 0x01, 0x00, 0x03, 55, 0x06, 42, 0x08, 50, 0x09, 43, 0x0A, 110, 0x00]
    e._decode_idu_parameter_events(idu_event_v57, time.monotonic())
    check(e.telemetry["idu"]["active_water_target"] == 55, "IDU sparse active water target")
    check(e.telemetry["idu"]["dhw_temperature"] == 42, "IDU sparse DHW temperature v0.5.7")
    check(e.telemetry["idu"]["phex_out_temperature"] == 50, "IDU sparse PHEX outlet v0.5.7")
    check("thermal_power_0a_candidate_kw" not in e.telemetry["idu"], "withdrawn 0x0A power telemetry still published")

    # Sparse ODU events: 0x11 tracks compressor frequency at higher cadence;
    # 0x0F remains raw after the former liquid-temperature label was disproved.
    odu_freq_event = parse_raw_payload("23000A010001FF110AEE")
    odu_temp_event = parse_raw_payload("23000A010001FF0F15EF")
    check(odu_freq_event and valid_hseries_frame(odu_freq_event) and e._is_odu_parameter_events(odu_freq_event), "ODU frequency event signature")
    check(odu_temp_event and valid_hseries_frame(odu_temp_event) and e._is_odu_parameter_events(odu_temp_event), "ODU temperature event signature")
    e._decode_odu_parameter_events(odu_freq_event, time.monotonic())
    e._decode_odu_parameter_events(odu_temp_event, time.monotonic())
    check(e.telemetry["odu"]["compressor_frequency_hz"] == 10, "ODU sparse compressor frequency")
    check(e.telemetry["odu"]["odu_event_param_0F_raw"] == 21, "ODU sparse 0x0F raw preservation")

    # Candidate COP estimator profile for the reference AHZ-044HCDS1. Test
    # piecewise integration directly with controlled monotonic timestamps.
    cand_cfg = copy.deepcopy(cfg)
    cand_cfg.setdefault("unit", {})["topology"] = "monobloc"
    cand_cfg["unit"]["model"] = "AHZ-044HCDS1"
    cand_cfg.setdefault("energy", {}).setdefault("candidate_cop", {})["enabled"] = True
    cand_cfg["energy"]["candidate_cop"]["persist_state"] = False
    ce = ProtocolEngine(cand_cfg, cli)
    ce.idu_event_params[0x0A] = 100       # retained raw only in v0.5.7
    ce.telemetry["aux"]["water_flow_raw"] = 14
    ce.telemetry["odu"]["compressor_frequency_hz"] = 40
    ce.candidate_energy_last_update_at = 1000.0
    ce.candidate_energy_last_day = ce._local_day()
    ce._integrate_candidate_energy(1060.0)
    cb = ce._candidate_day_bucket()
    check("thermal_0a_kwh" not in cb, "withdrawn 0x0A thermal integration still active")
    check(abs(cb["circulation_kwh"] - (0.099 / 60.0)) < 1e-6, "circulation residual integration")
    check(abs(cb["fan_kwh"] - (0.082 / 60.0)) < 1e-6, "fan residual integration")
    ce._add_op94_candidate_energy(100.0)
    ce.native_output_active_day = ce._local_day()
    ce.native_output_state["days"][ce.native_output_active_day] = {"total_kwh": 0.4, "buckets": {}}
    ce._publish_candidate_energy(force=True)
    corrected = float(ce.telemetry["energy"]["electrical_energy_corrected_today_candidate_kwh"])
    check(corrected > 0.102, "corrected electrical candidate did not include residuals")
    check(float(ce.telemetry["energy"]["cop_native_corrected_candidate"]) > 0, "native corrected COP candidate missing")
    ce.client = _DiscoveryClient()
    ce.publish_discovery()
    for object_id in ("energy_cop_native_op94_candidate", "energy_cop_native_corrected_candidate"):
        cfg_msgs = [payload for topic, payload, _q, _r in ce.client.messages
                    if topic == f"homeassistant/sensor/hisense_hnet/{object_id}/config"]
        check(cfg_msgs and cfg_msgs[-1].startswith("{"), f"v0.5.7 native COP discovery missing {object_id}")

    # ODU-controller (documented 243/current 0xF3) C0 sample is captured raw.
    f3 = parse_raw_payload("F30130010000FFC0060100040020300000000000005916248E04003C285500093803CF00000000340011001600000072")
    check(f3 and valid_hseries_frame(f3) and e._is_odu_controller_status(f3), "F3 controller sample")
    e._decode_odu_controller_status(f3)
    check(e.telemetry["odu_controller"]["op_raw"] == 0xC0, "F3 op decode")

    # Current-installation DHW ON/running status. Service inference combines the
    # system state with IDU target/flow rather than cycle_mode_raw alone.
    dhw_running = parse_raw_payload("49003001010100613E0040102814371800000016161616161616160000808080000000000000000000000000000000AD")
    check(dhw_running and valid_hseries_frame(dhw_running), "DHW running status invalid")
    e.state.apply_status(dhw_running)
    t0 = time.monotonic()
    e.telemetry["idu"].update({
        "water_setpoint": 55,
        "water_flow_raw": 16,
        "water_inlet_temperature_candidate": 51,
        "water_out_temperature_candidate": 56,
    })
    for key in ("water_setpoint", "water_flow_raw", "water_inlet_temperature_candidate", "water_out_temperature_candidate"):
        e.telemetry_updated_at["idu"][key] = t0
    e._refresh_derived_operation(t0)
    check(e.active_service_candidate == "dhw", "DHW service inference")
    check(e.active_service_confidence >= 95, "DHW service confidence")
    check(e.telemetry["derived"]["dhw_heating_candidate"] is True, "DHW heating candidate")

    # Thermal integration is opt-in in 0.5.2 because IDU inlet/outlet samples
    # are sparse on the reference unit. Enable it only for this arithmetic test.
    e.cfg.setdefault("energy", {})["thermal_metering_enabled"] = True
    e.telemetry["aux"]["water_flow_m3h_approx"] = 0.96  # 16 L/min for arithmetic regression
    e.telemetry_updated_at["aux"]["water_flow_m3h_approx"] = t0
    # One minute at 16 L/min and delta-T 5 K is about 5.581 kW and 0.093 kWh.
    e._update_energy(t0)
    t1 = t0 + 60.0
    for key in ("water_flow_raw", "water_inlet_temperature_candidate", "water_out_temperature_candidate"):
        e.telemetry_updated_at["idu"][key] = t1
    e.telemetry_updated_at["aux"]["water_flow_m3h_approx"] = t1
    e._update_energy(t1)
    power = float(e.telemetry["energy"]["thermal_power_candidate_kw"])
    today = float(e.telemetry["energy"]["thermal_energy_today_candidate_kwh"])
    check(abs(power - 5.5813) < 0.01, f"thermal power candidate {power}")
    check(0.09 < today < 0.10, f"thermal energy integration {today}")
    day = e._local_day()
    check(e.energy_state["days"][day]["services"].get("dhw", 0) > 0, "DHW energy bucket")

    # A non-zero temperature difference with zero flow is not a valid thermal
    # measurement. Clear delta-T, report zero instantaneous power and do not
    # seed the integration clock.
    zero_cfg = copy.deepcopy(cfg)
    zero_cfg.setdefault("energy", {})["thermal_metering_enabled"] = True
    zero_engine = ProtocolEngine(zero_cfg, cli)
    zero_now = time.monotonic()
    zero_engine.telemetry["idu"].update({
        "water_flow_raw": 0,
        "water_inlet_temperature_candidate": 26,
        "water_out_temperature_candidate": 28,
    })
    for key in ("water_flow_raw", "water_inlet_temperature_candidate", "water_out_temperature_candidate"):
        zero_engine.telemetry_updated_at["idu"][key] = zero_now
    zero_engine._update_energy(zero_now)
    check(zero_engine.telemetry["energy"]["valid"] is False, "zero-flow energy marked valid")
    check(zero_engine.telemetry["energy"]["delta_t_candidate_c"] is None, "zero-flow delta-T remained published")
    check(zero_engine.telemetry["energy"]["thermal_power_candidate_kw"] == 0.0, "zero-flow power is not zero")
    check(zero_engine.energy_last_sample_at == 0.0, "zero-flow sample seeded energy integration")

    # Fresh instantaneous energy becomes invalid as soon as its source IDU
    # telemetry exceeds the configured age limit.
    zero_engine.telemetry["idu"]["water_flow_raw"] = 16
    for key in ("water_flow_raw", "water_inlet_temperature_candidate", "water_out_temperature_candidate"):
        zero_engine.telemetry_updated_at["idu"][key] = zero_now
    zero_engine._update_energy(zero_now)
    check(zero_engine.telemetry["energy"]["valid"] is True, "fresh energy sample not valid")
    zero_engine._invalidate_stale_energy(zero_now + 91.0)
    check(zero_engine.telemetry["energy"]["valid"] is False, "stale energy sample remained valid")
    check(zero_engine.telemetry["energy"]["delta_t_candidate_c"] is None, "stale delta-T remained published")

    # Installation-aware Pool handling. This installation explicitly has no Pool:
    # even a stale/contradictory physical shadow must not classify energy as Pool,
    # and Remote Command generation safely forces bit 4 (0x08) to zero.
    e.state.values["dhw_status_raw"] = 0
    e.state.values["mode_raw"] = 0x40
    changed_pool = {}
    e.state._derive(changed_pool)
    e.telemetry["idu"]["water_setpoint"] = e.state.values["pool_setpoint"]
    e.telemetry["idu"]["water_flow_raw"] = 10
    e.remote_cycle_enable_raw = 0x08
    service, confidence, _ = e._infer_active_service(t1)
    check(service != "pool", "explicitly absent Pool must not be inferred active")

    e.addresses.learn("remote_system", 0x29, "selftest", 100)
    e.remote_cycle_enable_raw = None
    cmd_no_pool = e.build_remote_command({}, lock_on=True)
    check((cmd_no_pool[16] & 0x08) == 0, "absent Pool must force Remote Command bit4 OFF")
    check(e._service_for_command("pool_setpoint") == "pool", "pool command classification")

    # A fresh AUTO profile is presence-unknown until positive evidence appears.
    cfg_auto = load_yaml(str(HERE / "config.example.yml"))
    cfg_auto.setdefault("capture", {})["enabled"] = False
    cfg_auto.setdefault("energy", {})["persist_state"] = False
    cfg_auto.setdefault("controller_profile_cache", {})["enabled"] = False
    e_auto = ProtocolEngine(cfg_auto, cli)
    check(e_auto.service_presence("cycle1") is None, "Cycle1 should start auto/unknown")
    e_auto._mark_service_present("cycle1", "selftest_positive_evidence", 95)
    check(e_auto.service_presence("cycle1") is True, "positive evidence did not promote Cycle1 presence")

    # HA discovery must tombstone Pool entities left retained by older versions.
    published = []
    original_publish = e.publish
    e.client = object()  # truthy stub: publish_discovery itself performs no client calls after monkeypatch
    e.publish = lambda topic, payload, retain=None, force=False: published.append((topic, str(payload)))  # type: ignore[method-assign]
    e.publish_discovery()
    pool_configs = [(t, v) for t, v in published if "/pool" in t or "pool_" in t]
    check(pool_configs and all(v == "" for t, v in pool_configs if "/config" in t), "Pool HA entities were not tombstoned")
    e.publish = original_publish  # type: ignore[method-assign]
    e.client = None

    # Return to the v0.5.5 default before discovery/cleanup tests.
    cfg.setdefault("energy", {})["thermal_metering_enabled"] = False

    # Startup cleanup removes volatile retained values while preserving the
    # topics' definitions. Discovery includes the new IDU temperatures and
    # makes them unavailable when their hourly source telemetry is stale.
    cleanup_engine = ProtocolEngine(cfg, cli)
    cleanup_engine.client = _DiscoveryClient()
    # OP61/OP63 are valid System-controller observations and must reset System
    # freshness even though their semantic values live under state/, not telemetry/system/.
    cleanup_engine.handle_frame(status)
    check(cleanup_engine.telemetry_last_seen_at["system"] > 0, "OP61 did not refresh System telemetry age")
    cleanup_engine._clear_volatile_retained()
    cleanup_messages = {(t, p) for t, p, _q, _r in cleanup_engine.client.messages}
    check(("hisense_hnet/telemetry/idu/water_inlet_temperature_candidate", "") in cleanup_messages,
          "startup cleanup missed retained IDU inlet temperature")
    check(("hisense_hnet/energy/delta_t_candidate_c", "") in cleanup_messages,
          "startup cleanup missed retained delta-T")
    check(("hisense_hnet/energy/electrical_energy_5min_candidate_wh", "") in cleanup_messages,
          "startup cleanup missed retained OP94 electrical energy candidate")
    check(("hisense_hnet/telemetry/odu/op94_interval_raw", "") in cleanup_messages,
          "startup cleanup missed legacy OP94 interval raw")
    check(("hisense_hnet/telemetry/odu/outdoor_temperature_candidate", "") in cleanup_messages,
          "startup cleanup missed legacy ODU temperature candidate")
    check(("hisense_hnet/diagnostic/op94_fresh", "") in cleanup_messages,
          "startup cleanup missed OP94 freshness diagnostic")
    cleanup_engine.telemetry["idu"]["water_inlet_temperature_candidate"] = 53
    cleanup_engine.telemetry["idu"]["water_out_temperature_candidate"] = 57
    cleanup_engine.client.messages.clear()
    cleanup_engine.publish_discovery()
    inlet_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                 if t == "homeassistant/sensor/hisense_hnet/idu_water_inlet_temperature_candidate/config"]
    check(inlet_cfg and '"availability_mode": "all"' in inlet_cfg[-1],
          "IDU inlet discovery lacks freshness availability")
    energy_valid_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                        if t == "homeassistant/binary_sensor/hisense_hnet/energy_valid/config"]
    check(energy_valid_cfg and energy_valid_cfg[-1] == "", "thermal metering should be tombstoned by default")
    op94_power_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                      if t == "homeassistant/sensor/hisense_hnet/energy_electrical_power_avg_candidate_w/config"]
    check(op94_power_cfg and '"unit_of_measurement": "W"' in op94_power_cfg[-1], "OP94 candidate electrical power discovery missing")
    old_op94_power_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                          if t == "homeassistant/sensor/hisense_hnet/energy_electrical_power_5min_candidate_kw/config"]
    check(old_op94_power_cfg and old_op94_power_cfg[-1] == "", "withdrawn OP94 electrical power discovery not tombstoned")
    power_basis_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                       if t == "homeassistant/sensor/hisense_hnet/op94_power_basis_seconds/config"]
    check(power_basis_cfg and power_basis_cfg[-1] == "", "withdrawn OP94 power-basis discovery not tombstoned")
    legacy_op94_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                       if t == "homeassistant/sensor/hisense_hnet/odu_op94_interval_raw/config"]
    check(legacy_op94_cfg and legacy_op94_cfg[-1] == "", "legacy OP94 interval discovery not tombstoned")

    # Canonical discovery after observed AUX/ODU samples.
    cleanup_engine._decode_aux_status(aux_cycle1)
    cleanup_engine._decode_odu_telemetry(odu28_cycle1)
    cleanup_engine.client.messages.clear()
    cleanup_engine.publish_discovery()
    flow_raw_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                    if t == "homeassistant/sensor/hisense_hnet/aux_water_flow_raw/config"]
    check(flow_raw_cfg and flow_raw_cfg[-1] != "", "AUX water flow raw discovery missing")
    flow_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                if t == "homeassistant/sensor/hisense_hnet/aux_water_flow_m3h_approx/config"]
    check(flow_cfg and "water_flow_m3h_approx" in flow_cfg[-1], "approximate water flow discovery missing")
    old_lpm_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                   if t == "homeassistant/sensor/hisense_hnet/aux_water_flow_l_min/config"]
    check(old_lpm_cfg and old_lpm_cfg[-1] == "", "withdrawn direct-L/min discovery not tombstoned")
    old_pump_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                    if t == "homeassistant/sensor/hisense_hnet/aux_water_pump_speed_raw/config"]
    check(old_pump_cfg and old_pump_cfg[-1] == "", "removed AUX pump alias not tombstoned")
    for object_id in ("energy_thermal_power_0a_candidate_kw", "energy_thermal_energy_0a_today_candidate_kwh",
                      "energy_cop_op94_candidate", "energy_cop_corrected_candidate",
                      "energy_thermal_output_today_kwh", "odu_idu_liquid_temperature_candidate",
                      "idu_water_out_temperature"):
        msgs = [p for t, p, _q, _r in cleanup_engine.client.messages
                if t == f"homeassistant/sensor/hisense_hnet/{object_id}/config"]
        check(msgs and msgs[-1] == "", f"withdrawn discovery not tombstoned: {object_id}")
    freq_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                if t == "homeassistant/sensor/hisense_hnet/odu_compressor_frequency_hz/config"]
    check(freq_cfg and '"unit_of_measurement": "Hz"' in freq_cfg[-1], "canonical compressor frequency discovery missing")
    current_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                   if t == "homeassistant/sensor/hisense_hnet/odu_compressor_current_a/config"]
    check(current_cfg and '"unit_of_measurement": "A"' in current_cfg[-1], "canonical compressor current discovery missing")
    diag_cfg = [p for t, p, _q, _r in cleanup_engine.client.messages
                if t == "homeassistant/sensor/hisense_hnet/addresses/config"]
    check(diag_cfg and '"enabled_by_default": false' in diag_cfg[-1], "diagnostic entity not disabled by default")
    for object_id in ("cycle1_water_eco_enabled", "cycle2_water_eco_enabled", "auto_heat_enabled", "quiet_mode_enabled", "night_mode_enabled"):
        cfg_msgs = [p for t, p, _q, _r in cleanup_engine.client.messages
                    if t == f"homeassistant/binary_sensor/hisense_hnet/{object_id}/config"]
        check(cfg_msgs and cfg_msgs[-1].startswith("{"), f"v0.5.5 discovery missing {object_id}")

    for object_id in ("energy_thermal_output_interval_raw", "energy_thermal_output_interval_kwh",
                      "energy_thermal_output_today_from_intervals_kwh", "energy_thermal_output_bucket_datetime"):
        cfg_msgs = [p for t, p, _q, _r in cleanup_engine.client.messages
                    if t == f"homeassistant/sensor/hisense_hnet/{object_id}/config"]
        check(cfg_msgs and cfg_msgs[-1].startswith("{"), f"v0.5.7 native Output discovery missing {object_id}")

    # Reset to baseline before transaction tests.
    e.state.apply_status(status)
    e.virtual_remote_active = True
    e.addresses.learn("system_controller", 0x49, "selftest", 100)

    # One HA/MQTT command can require a fresh OP61 before writing. The request is
    # queued, then resumes automatically only after the supplemental response
    # chain has been quiet for the configured settle interval.
    cfg.setdefault("control", {}).setdefault("transaction", {})["always_refresh_before_write"] = True
    refresh_requests = []
    sent = []
    e.send_status_request = lambda reason="manual": refresh_requests.append(reason)  # type: ignore[method-assign]
    e.send_raw = lambda payload, reason="": sent.append((list(payload), reason))  # type: ignore[method-assign]
    e.start_control_transaction("dhw", "ON", {"dhw_enabled": True})
    check(e.pending_control_after_refresh is not None, "control was not queued for fresh status")
    check(refresh_requests and not sent, "prewrite refresh did not defer the locked command")
    queued_at = float(e.pending_control_after_refresh["queued_at"])
    e.state.apply_status(status, queued_at + 0.01)
    e.state_synchronized = True
    e.last_system_controller_event_at = queued_at + 0.02
    e._tick_pending_control_refresh(queued_at + 0.30)
    check(e.pending_control_after_refresh is None, "queued control did not resume after fresh status")
    check(sent and frame_hex(with_hseries_checksum(sent[0][0])) == expected_on, "queued control did not send locked command")
    e.transaction = None

    # Transaction manager: locked command -> target confirmation -> automatic unlock.
    sent.clear()
    e.start_control_transaction("dhw", "ON", {"dhw_enabled": True}, refreshed=True)
    check(sent and frame_hex(with_hseries_checksum(sent[0][0])) == expected_on, "transaction did not send locked command")
    tx = e.transaction
    check(tx is not None and tx.phase == "command_sent", "transaction start phase")
    now = time.monotonic()
    e._handle_transaction_ack(0x49, now)
    lock_on_changed = e.state.apply_parameter_update(lock_on, now + 0.01)
    e._transaction_observe_state(lock_on_changed, 0x49, now + 0.01)
    dhw_on_update = parse_raw_payload("49000C01010100633E1480C4")
    check(dhw_on_update and valid_hseries_frame(dhw_on_update), "DHW ON update invalid")
    dhw_changed = e.state.apply_parameter_update(dhw_on_update, now + 0.02)
    e._transaction_observe_state(dhw_changed, 0x49, now + 0.02)
    check(e.transaction is not None and e.transaction.target_confirmed, "transaction target not confirmed")
    e.transaction.last_controller_event_at = now - 1.0
    e._tick_transaction(now + 0.5)
    check(len(sent) >= 2 and e.transaction is not None and e.transaction.phase == "unlock_sent", "automatic unlock not sent")
    unlock_tx_wire = with_hseries_checksum(sent[-1][0])
    check(unlock_tx_wire[9] == 0x00 and unlock_tx_wire[11] == 0x00, "transaction unlock locks not zero")
    check(unlock_tx_wire[16] & 0x04, "transaction unlock did not preserve confirmed DHW ON")
    lock_off_changed = e.state.apply_parameter_update(lock_off, now + 0.6)
    e._transaction_observe_state(lock_off_changed, 0x49, now + 0.6)
    check(e.transaction is not None and e.transaction.result == "success", "transaction did not complete after lock-off confirmation")

    # ACK is transport acknowledgement only.  It must never confirm a requested
    # state without a subsequent authoritative controller status/update.
    sent.clear()
    e.start_control_transaction("dhw_setpoint", "54", {"dhw_setpoint": 54}, refreshed=True)
    check(e.transaction is not None, "ACK-only transaction missing")
    ack_now = time.monotonic()
    e._handle_transaction_ack(0x49, ack_now)
    check(e.transaction.command_ack is True, "command ACK not recorded")
    check(e.transaction.target_confirmed is False, "ACK incorrectly confirmed requested state")
    unchanged = e.state.apply_status(status, ack_now + 0.01)
    e._transaction_observe_state(unchanged, 0x49, ack_now + 0.01)
    check(e.transaction.target_confirmed is False, "unchanged controller status incorrectly confirmed request")
    e.transaction = None

    # Fail-safe path: if a requested value is not confirmed, unlock from the
    # freshest real state instead of imposing the unconfirmed request.
    sent.clear()
    e.start_control_transaction("dhw_setpoint", "54", {"dhw_setpoint": 54}, refreshed=True)
    check(e.transaction is not None, "failsafe transaction missing")
    e.transaction.started_at = time.monotonic() - 2.0
    e._tick_transaction(time.monotonic())
    check(len(sent) >= 2, "failsafe unlock was not sent")
    failsafe_unlock = sent[-1][0]
    check(failsafe_unlock[9] == 0 and failsafe_unlock[11] == 0, "failsafe unlock did not clear locks")
    check(failsafe_unlock[14] == 55, "failsafe unlock imposed unconfirmed DHW setpoint")

    # Dry-run TX must seed neither short echo matching nor semantic origin history.
    class _DummyPublishClient:
        def publish(self, *args, **kwargs):
            return None
    io_engine = ProtocolEngine(copy.deepcopy(cfg), cli)
    io_engine.client = _DummyPublishClient()
    io_engine.tx_echoes.clear()
    io_engine.tx_origin_history.clear()
    io_engine.send_raw(unlocked, "selftest_dry_run")
    check(not io_engine.tx_echoes, "dry-run TX incorrectly seeded echo suppression")
    check(not io_engine.tx_origin_history, "dry-run TX incorrectly seeded self-origin history")

    # TX echo is consumed exactly once for latency accounting.
    io_engine.tx_echoes.append((expected_unlock, time.monotonic()))
    check(io_engine._consume_tx_echo(unlocked_wire, time.monotonic()) is True, "TX echo not consumed")
    check(io_engine._consume_tx_echo(unlocked_wire, time.monotonic()) is False, "TX echo consumed twice")

    # Regression for the real bridge/MQTT delay: a local 0x29 command echoed
    # after six seconds remains a short-window echo and never proves Hi-Mit presence.
    delayed_now = time.monotonic()
    io_engine.tx_echoes.append((expected_unlock, delayed_now - 6.0))
    io_engine.physical_remote_last_seen = 0.0
    io_engine.handle_frame(unlocked_wire)
    check(io_engine.physical_remote_last_seen == 0.0, "six-second TX echo falsely marked physical Hi-Mit present")
    check(io_engine.tx_echo_last_latency_ms >= 5900.0, "delayed TX echo latency was not recorded")
    check(io_engine.tx_echo_slow_count >= 1, "delayed TX echo was not counted as slow")

    # v0.5.5 semantic origin ledger outlives the one-shot echo entry. A frame
    # sent by this daemon may be ACKed yet cannot become state/presence evidence
    # merely because P1P2MQTT repeats it late or more than once.
    origin_now = time.monotonic()
    io_engine.tx_echoes.clear()
    io_engine.tx_origin_history = [(expected_unlock, origin_now - 20.0, "tx#99:selftest")]
    io_engine.physical_remote_last_seen = 0.0
    before_shadow = io_engine.remote_cycle_enable_raw
    io_engine.handle_frame(unlocked_wire)
    check(io_engine.self_origin_suppressed == 1, "late self-origin frame not suppressed")
    check(io_engine.physical_remote_last_seen == 0.0, "late self-origin frame falsely marked physical Hi-Mit")
    check(io_engine.remote_cycle_enable_raw == before_shadow, "self-origin Remote Command altered command shadow")

    # The semantic origin window expires; history is not permanent.
    expired_now = time.monotonic()
    io_engine.tx_origin_history = [(expected_unlock, expired_now - 61.0, "expired")]
    check(io_engine._recent_self_origin_reason(unlocked_wire, expired_now) is None, "expired self-origin entry was retained")

    # Conflict is a live state, not a permanent latch. Once the physical-remote
    # timeout expires, both the MQTT state and the one-shot log guard reset.
    physical_now = time.monotonic()
    e.physical_remote_last_seen = physical_now
    e.firmware_auto_ack_conflict_reported = True
    check(e._refresh_firmware_auto_ack_conflict(physical_now) is True, "active conflict not detected")
    timeout = float(e.cfg.get("learning", {}).get("physical_remote_timeout", 90))
    check(e._refresh_firmware_auto_ack_conflict(physical_now + timeout + 0.1) is False, "expired conflict not cleared")
    check(not e.firmware_auto_ack_conflict_reported, "conflict log guard remained latched")

    print("hnet2mqtt v0.5.7 offline self-test: PASS")
    print("  - internal daily NDJSON capture primitive: OK")
    print("  - OP61 parameters 23..37 raw retention + OP63 extended raw IDs: OK")
    print("  - Cycle 1/2 Water ECO + Auto Heat read-only decode: OK")
    print("  - Favourite Quiet/Night OP90 decode: OK")
    print("  - conservative unmapped-state write preservation guard: OK")
    print("  - known DHW ON locked frame: OK")
    print("  - known lock release frame: OK")
    print("  - WRITE_LOCK1/2 decode: OK")
    print("  - OP60 topology + OP65 controller limits: OK")
    print("  - firmware-local ACK classification / no software double-ACK: OK")
    print("  - AUX/IDU/ODU/F3 telemetry samples + Alessio ODU offsets: OK")
    print("  - OP93/OP94 packed date/time + paired candidate Wh/W decode: OK")
    print("  - OP64 native Output bucket decode + retransmission-safe daily total: OK")
    print("  - virtual AUX poll + firmware ACK classification: OK")
    print("  - AUX polling firmware-safety gate: OK")
    print("  - completed transaction does not block AUX polling: OK")
    print("  - observation-driven HA telemetry discovery: OK")
    print("  - installation-aware service inference + Pool absence handling: OK")
    print("  - corrected AUX flow raw/candidate semantics + WP1 PWM command: OK")
    print("  - sparse IDU/ODU parameter-event decode + raw preservation: OK")
    print("  - 0x0A power withdrawal + residual electrical/native OP64 COP arithmetic: OK")
    print("  - zero-flow/stale energy invalidation: OK")
    print("  - volatile retained cleanup + telemetry freshness: OK")
    print("  - fresh-status queued control flow: OK")
    print("  - transactional lock -> command -> unlock: OK")
    print("  - ACK is not state confirmation + timeout fail-safe preserves observed state: OK")
    print("  - dry-run TX echo-suppression fix: OK")
    print("  - TX echo suppression primitive: OK")
    print("  - short TX echo + long self-origin suppression regressions: OK")
    print("  - live firmware ACK conflict reset: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
