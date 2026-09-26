#!/usr/bin/env python3
"""Retained MQTT garbage collector for hnet2mqtt upgrades.

The collector is intentionally conservative:
- remove Home Assistant discovery owned by hnet2mqtt that is not supported by
  the target release manifest;
- always remove the historical HI-THERMA discovery namespace;
- remove retained state topics explicitly withdrawn by prior releases;
- when local thermal metering is disabled, remove its retained experimental
  state so old values cannot survive as broker debris.

It never deletes the entire publish prefix and never touches arbitrary topics
outside hnet2mqtt-owned discovery/state paths.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Tuple

import paho.mqtt.client as mqtt

from hnet2mqtt import load_yaml

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "mqtt_discovery_manifest_v0.5.7.json"

REMOVED_RETAINED_SUFFIXES = {
    # v0.5.0 OP94/ODU candidates withdrawn in v0.5.1.
    "energy/electrical_energy_5min_candidate_wh",
    "energy/electrical_power_5min_candidate_kw",
    "energy/flow_candidate_l_min",
    "energy/flow_source_candidate",
    "diagnostic/op94_power_basis_seconds",
    "diagnostic/flow_candidate_fresh",
    "telemetry/odu/frequency_candidate_raw",
    "telemetry/odu/current_candidate_raw",
    "telemetry/odu/evo_candidate_raw",
    "telemetry/odu/field17_raw",
    "telemetry/odu/field18_raw",
    "telemetry/odu/field19_raw",
    "telemetry/odu/field27_raw",
    "telemetry/odu/outdoor_temperature_candidate",
    "telemetry/odu/evap_gas_temperature_candidate",
    "telemetry/odu/discharge_temperature_candidate",
    "telemetry/odu/op94_interval_raw",
    # v0.5.1 AUX pump alias remains removed. v0.5.5 revives water_flow_raw
    # as the canonical wire value and withdraws the incorrect direct-L/min name.
    "telemetry/aux/water_pump_speed_raw",
    "telemetry/aux/water_flow_l_min",
    # v0.5.7 semantic corrections.
    "telemetry/aux/water_flow_m3h_candidate",
    "telemetry/idu/water_out_temperature",
    "telemetry/idu/thermal_power_0a_candidate_kw",
    "telemetry/odu/odu_event_idu_liquid_temperature_candidate",
    "energy/thermal_power_0a_candidate_kw",
    "energy/thermal_energy_0a_today_candidate_kwh",
    "energy/cop_op94_candidate",
    "energy/cop_corrected_candidate",
    "energy/thermal_output_today_kwh",
}

THERMAL_RETAINED_SUFFIXES = {
    "diagnostic/flow_candidate_fresh",
    "energy/valid",
    "energy/flow_candidate_l_min",
    "energy/flow_source_candidate",
    "energy/delta_t_candidate_c",
    "energy/thermal_power_candidate_kw",
    "energy/thermal_power_abs_candidate_kw",
    "energy/thermal_energy_today_candidate_kwh",
    "energy/thermal_energy_net_today_candidate_kwh",
    "energy/thermal_energy_total_candidate_kwh",
    "energy/dhw_thermal_energy_today_candidate_kwh",
    "energy/cycle1_thermal_energy_today_candidate_kwh",
    "energy/cycle2_thermal_energy_today_candidate_kwh",
    "energy/pool_thermal_energy_today_candidate_kwh",
    "energy/unknown_thermal_energy_today_candidate_kwh",
    "energy/daily_json",
}

THERMAL_DISCOVERY = {
    ("binary_sensor", "energy_valid"),
    ("sensor", "energy_delta_t_candidate_c"),
    ("sensor", "energy_thermal_power_candidate_kw"),
    ("sensor", "energy_thermal_power_abs_candidate_kw"),
    ("sensor", "energy_thermal_energy_today_candidate_kwh"),
    ("sensor", "energy_thermal_energy_net_today_candidate_kwh"),
    ("sensor", "energy_thermal_energy_total_candidate_kwh"),
    ("sensor", "energy_dhw_thermal_energy_today_candidate_kwh"),
    ("sensor", "energy_cycle1_thermal_energy_today_candidate_kwh"),
    ("sensor", "energy_cycle2_thermal_energy_today_candidate_kwh"),
    ("sensor", "energy_pool_thermal_energy_today_candidate_kwh"),
    ("sensor", "energy_unknown_thermal_energy_today_candidate_kwh"),
}

V052_ONLY_DISCOVERY = {
    ("binary_sensor", "energy_op94_candidate_valid"),
    ("binary_sensor", "op94_bucket_basis_valid"),
    ("sensor", "energy_electrical_energy_interval_candidate_wh"),
    ("sensor", "energy_electrical_power_avg_candidate_w"),
    ("sensor", "op93_interval_seconds"),
    ("sensor", "op93_seen_count"),
    ("sensor", "op94_bucket_basis_seconds"),
    ("sensor", "op94_missing_response_count"),
    ("sensor", "op94_paired_count"),
    ("sensor", "op94_response_latency_ms"),
    ("sensor", "op94_unpaired_response_count"),
}

V052_ONLY_RETAINED_SUFFIXES = {
    "diagnostic/op93_seen_count",
    "diagnostic/op93_interval_seconds",
    "diagnostic/op93_timestamp_raw",
    "diagnostic/op94_bucket_basis_seconds",
    "diagnostic/op94_bucket_basis_valid",
    "diagnostic/op94_response_latency_ms",
    "diagnostic/op94_paired_count",
    "diagnostic/op94_missing_response_count",
    "diagnostic/op94_unpaired_response_count",
    "energy/electrical_energy_interval_candidate_wh",
    "energy/electrical_power_avg_candidate_w",
    "energy/op94_candidate_valid",
}

# v0.5.3 added no Home Assistant discovery entities; its new evidence lives on
# MQTT state/diagnostic topics only. Keep an explicit set for rollback symmetry.
V053_ONLY_DISCOVERY: set[Tuple[str, str]] = set()
V053_ONLY_RETAINED_SUFFIXES = {
    "state/cycle1_water_eco_enabled",
    "state/cycle2_water_eco_enabled",
    "diagnostic/control_preservation_guard_active",
    "diagnostic/control_preservation_guard_detail",
}

# v0.5.4 surfaces controlled ECO/Auto Heat/Quiet/Night observations, controller
# clock diagnostics, and the semantic self-origin filter.
V054_ONLY_DISCOVERY = {
    ("binary_sensor", "auto_heat_enabled"),
    ("binary_sensor", "cycle1_water_eco_enabled"),
    ("binary_sensor", "cycle2_water_eco_enabled"),
    ("binary_sensor", "night_mode_enabled"),
    ("binary_sensor", "op94_timestamp_matches_op93"),
    ("binary_sensor", "quiet_mode_enabled"),
    ("sensor", "op93_controller_datetime"),
    ("sensor", "self_origin_suppressed"),
    ("sensor", "self_origin_window_seconds"),
}
V054_ONLY_RETAINED_SUFFIXES = {
    "state/auto_heat_enabled",
    "state/quiet_mode_enabled",
    "state/night_mode_enabled",
    "state/quiet_mode_raw",
    "state/night_mode_raw",
    "diagnostic/op93_controller_datetime",
    "diagnostic/op94_timestamp_raw",
    "diagnostic/op94_controller_datetime",
    "diagnostic/op94_timestamp_matches_op93",
    "diagnostic/self_origin_suppressed",
    "diagnostic/self_origin_last_reason",
    "diagnostic/self_origin_window_seconds",
    "energy/electrical_bucket_datetime",
}
# v0.5.5 corrects AUX flow semantics and adds candidate native thermal/COP
# entities plus sparse event-driven telemetry.
V055_ONLY_DISCOVERY = {
    ("sensor", "idu_gas_temperature"),
    ("sensor", "idu_liquid_temperature"),
    ("sensor", "idu_water_out_temperature"),
    ("sensor", "idu_water_inlet_temperature"),
    ("sensor", "idu_thermal_output_0a_raw"),
    ("sensor", "aux_water_flow_raw"),
    ("sensor", "aux_water_flow_m3h_candidate"),
    ("sensor", "energy_thermal_power_0a_candidate_kw"),
    ("sensor", "energy_thermal_energy_0a_today_candidate_kwh"),
    ("sensor", "energy_electrical_energy_op94_today_candidate_kwh"),
    ("sensor", "energy_electrical_energy_circulation_today_estimate_kwh"),
    ("sensor", "energy_electrical_energy_standby_today_estimate_kwh"),
    ("sensor", "energy_electrical_energy_fan_today_estimate_kwh"),
    ("sensor", "energy_electrical_energy_corrected_today_candidate_kwh"),
    ("sensor", "energy_residual_electrical_power_estimate_w"),
    ("sensor", "energy_fan_power_estimate_w"),
    ("sensor", "energy_cop_op94_candidate"),
    ("sensor", "energy_cop_corrected_candidate"),
}
V055_ONLY_RETAINED_SUFFIXES = {
    "telemetry/aux/water_flow_raw",
    "telemetry/aux/water_flow_m3h_candidate",
    "telemetry/idu/gas_temperature",
    "telemetry/idu/liquid_temperature",
    "telemetry/idu/water_out_temperature",
    "telemetry/idu/water_inlet_temperature",
    "telemetry/idu/thermal_output_0a_raw",
    "telemetry/idu/thermal_power_0a_candidate_kw",
    "telemetry/odu/odu_event_idu_liquid_temperature_candidate",
    "telemetry/odu/odu_event_compressor_frequency_hz",
    "energy/thermal_power_0a_candidate_kw",
    "energy/thermal_energy_0a_today_candidate_kwh",
    "energy/electrical_energy_op94_today_candidate_kwh",
    "energy/electrical_energy_circulation_today_estimate_kwh",
    "energy/electrical_energy_standby_today_estimate_kwh",
    "energy/electrical_energy_fan_today_estimate_kwh",
    "energy/electrical_energy_corrected_today_candidate_kwh",
    "energy/residual_electrical_power_estimate_w",
    "energy/fan_power_estimate_w",
    "energy/cop_op94_candidate",
    "energy/cop_corrected_candidate",
    "energy/candidate_energy_json",
}


# v0.5.6 adds native OP64 Output-energy buckets and native-thermal COP views.
V056_ONLY_DISCOVERY = {
    ("sensor", "energy_thermal_output_interval_raw"),
    ("sensor", "energy_thermal_output_interval_kwh"),
    ("sensor", "energy_thermal_output_today_kwh"),
    ("sensor", "energy_thermal_output_bucket_datetime"),
    ("sensor", "energy_cop_native_op94_candidate"),
    ("sensor", "energy_cop_native_corrected_candidate"),
}
V056_ONLY_RETAINED_SUFFIXES = {
    "diagnostic/op64_timestamp_raw",
    "diagnostic/op64_controller_datetime",
    "diagnostic/op64_payload_hex",
    "energy/thermal_output_interval_raw",
    "energy/thermal_output_interval_kwh",
    "energy/thermal_output_bucket_datetime",
    "energy/thermal_output_today_kwh",
    "energy/thermal_output_native_json",
    "energy/cop_native_op94_candidate",
    "energy/cop_native_corrected_candidate",
}

# v0.5.7 promotes cross-installation-confirmed IDU semantics, renames coarse
# flow engineering values as approximate, and withdraws misleading 0x0A/F2 labels.
V057_ONLY_DISCOVERY = {
    ("sensor", "idu_dhw_temperature"),
    ("sensor", "idu_phex_out_temperature"),
    ("sensor", "idu_active_water_target"),
    ("sensor", "aux_water_flow_m3h_approx"),
    ("sensor", "idu_water_flow_m3h_approx"),
    ("sensor", "energy_thermal_output_today_from_intervals_kwh"),
}
V057_ONLY_RETAINED_SUFFIXES = {
    "telemetry/idu/dhw_temperature",
    "telemetry/idu/phex_out_temperature",
    "telemetry/idu/active_water_target",
    "telemetry/aux/water_flow_m3h_approx",
    "telemetry/idu/water_flow_m3h_approx",
    "telemetry/odu/odu_event_param_0F_raw",
    "energy/thermal_output_today_from_intervals_kwh",
}



def make_client(client_id: str) -> mqtt.Client:
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    except (AttributeError, TypeError):
        return mqtt.Client(client_id=client_id)


def reason_int(reason: Any) -> int:
    try:
        return int(reason)
    except Exception:
        return 0 if str(reason).lower() in {"success", "0"} else 1


def load_allowed() -> Tuple[set[Tuple[str, str]], set[str]]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = data["allowed_discovery"]
    discovery = {(str(x["component"]), str(x["object_id"])) for x in entries}
    state_suffixes = {
        str(x["state_topic_suffix"]) for x in entries if x.get("state_topic_suffix")
    }
    return discovery, state_suffixes


def discovery_parts(topic: str, dp: str) -> Tuple[str, str, str] | None:
    prefix = dp.rstrip("/") + "/"
    if not topic.startswith(prefix):
        return None
    parts = topic[len(prefix):].split("/")
    if len(parts) != 4 or parts[-1] != "config":
        return None
    component, topic_node, object_id, _ = parts
    return component, topic_node, object_id


def discovery_key(topic: str, dp: str) -> Tuple[str, str] | None:
    parts = discovery_parts(topic, dp)
    return None if parts is None else (parts[0], parts[2])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--config", default="config.yml")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--rollback-to-v051", action="store_true")
    mode.add_argument("--rollback-to-v052", action="store_true")
    mode.add_argument("--rollback-to-v053", action="store_true")
    mode.add_argument("--rollback-to-v054", action="store_true")
    mode.add_argument("--rollback-to-v055", action="store_true")
    mode.add_argument("--rollback-to-v056", action="store_true")
    ap.add_argument("--scan-seconds", type=float, default=3.0)
    ap.add_argument("--backup-dir")
    args = ap.parse_args()

    cfg = load_yaml(args.config)
    mcfg = cfg.get("mqtt", {})
    hcfg = cfg.get("home_assistant", {})
    broker = str(mcfg.get("broker", "127.0.0.1"))
    port = int(mcfg.get("port", 1883))
    user = str(mcfg.get("username", "") or "")
    password = str(mcfg.get("password", "") or "")
    prefix = str(mcfg.get("publish_prefix", "hisense_hnet")).rstrip("/")
    dp = str(hcfg.get("discovery_prefix", "homeassistant")).rstrip("/")
    node = str(hcfg.get("node_id", "hisense_hnet"))
    thermal_enabled = bool(cfg.get("energy", {}).get("thermal_metering_enabled", False))
    rolling_back = bool(args.rollback_to_v051 or args.rollback_to_v052 or args.rollback_to_v053 or args.rollback_to_v054 or args.rollback_to_v055 or args.rollback_to_v056)

    allowed, allowed_state_suffixes = load_allowed()
    retained: Dict[str, bytes] = {}
    connected = {"ok": False, "error": ""}

    def on_connect(client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        rc = reason_int(reason_code)
        if rc != 0:
            connected["error"] = str(reason_code)
            return
        connected["ok"] = True
        client.subscribe(f"{dp}/#", qos=0)
        client.subscribe(f"{prefix}/#", qos=0)

    def on_message(client: mqtt.Client, userdata: Any, msg: Any) -> None:
        if msg.retain:
            retained[msg.topic] = bytes(msg.payload)

    c = make_client(f"hnet2mqtt_gc_{int(time.time())}")
    if user:
        c.username_pw_set(user, password)
    c.on_connect = on_connect
    c.on_message = on_message
    c.connect(broker, port, 60)
    c.loop_start()
    time.sleep(max(1.0, args.scan_seconds))
    c.loop_stop()
    c.disconnect()
    if not connected["ok"]:
        raise SystemExit(f"MQTT connection failed: {connected['error'] or 'unknown error'}")

    stale: Dict[str, Dict[str, Any]] = {}

    orphan_state_candidates: Dict[str, str] = {}

    for topic, payload_b in retained.items():
        payload = payload_b.decode("utf-8", errors="replace")
        if topic.startswith(dp + "/") and topic.endswith("/config"):
            try:
                body = json.loads(payload)
            except Exception:
                continue
            key = discovery_key(topic, dp)
            state_topic = str(body.get("state_topic", ""))
            uid = str(body.get("unique_id", ""))
            dev = body.get("device", {}) or {}
            identifiers = dev.get("identifiers", []) or []
            dparts = discovery_parts(topic, dp)
            topic_node = dparts[1] if dparts else ""

            legacy_hitherma = state_topic.startswith("HI-THERMA/") and topic_node.startswith("hisense_hnet")
            owned_current = topic_node == node or uid.startswith(node + "_") or node in identifiers
            reason = None
            if legacy_hitherma:
                reason = "legacy HI-THERMA discovery"
            elif args.rollback_to_v056 and owned_current and key in V057_ONLY_DISCOVERY:
                reason = "v0.5.7-only discovery during rollback"
            elif args.rollback_to_v055 and owned_current and key in (V056_ONLY_DISCOVERY | V057_ONLY_DISCOVERY):
                reason = "post-v0.5.5 discovery during rollback"
            elif args.rollback_to_v054 and owned_current and key in (V055_ONLY_DISCOVERY | V056_ONLY_DISCOVERY | V057_ONLY_DISCOVERY):
                reason = "v0.5.5-only discovery during rollback"
            elif args.rollback_to_v053 and owned_current and key in (V054_ONLY_DISCOVERY | V055_ONLY_DISCOVERY | V056_ONLY_DISCOVERY | V057_ONLY_DISCOVERY):
                reason = "post-v0.5.3 discovery during rollback"
            elif args.rollback_to_v052 and owned_current and key in (V053_ONLY_DISCOVERY | V054_ONLY_DISCOVERY | V055_ONLY_DISCOVERY | V056_ONLY_DISCOVERY | V057_ONLY_DISCOVERY):
                reason = "post-v0.5.2 discovery during rollback"
            elif args.rollback_to_v051 and owned_current and key in (V052_ONLY_DISCOVERY | V053_ONLY_DISCOVERY | V054_ONLY_DISCOVERY | V055_ONLY_DISCOVERY | V056_ONLY_DISCOVERY | V057_ONLY_DISCOVERY):
                reason = "post-v0.5.1 discovery during rollback"
            elif not rolling_back and owned_current and key and key not in allowed:
                reason = "not present in v0.5.7 discovery manifest"
            elif not rolling_back and owned_current and not thermal_enabled and key in THERMAL_DISCOVERY:
                reason = "thermal metering disabled"
            if reason:
                stale[topic] = {"reason": reason, "payload": payload}
                if state_topic.startswith(prefix + "/"):
                    suffix = state_topic[len(prefix) + 1:]
                    if suffix not in allowed_state_suffixes:
                        orphan_state_candidates[state_topic] = "orphan state of removed discovery"
            continue

        if topic.startswith(prefix + "/"):
            suffix = topic[len(prefix) + 1:]
            reason = None
            raw_param = re.fullmatch(r"state/param_(\d+)_raw", suffix)
            is_v053_raw_param = bool(raw_param and int(raw_param.group(1)) >= 23)
            is_v055_event_param = bool(re.fullmatch(r"telemetry/(idu|odu)/event_param_[0-9A-F]{2}_raw", suffix))
            if args.rollback_to_v056 and suffix in V057_ONLY_RETAINED_SUFFIXES:
                reason = "v0.5.7-only retained state during rollback"
            elif args.rollback_to_v055 and suffix in (V056_ONLY_RETAINED_SUFFIXES | V057_ONLY_RETAINED_SUFFIXES):
                reason = "post-v0.5.5 retained state during rollback"
            elif args.rollback_to_v054 and (suffix in (V055_ONLY_RETAINED_SUFFIXES | V056_ONLY_RETAINED_SUFFIXES | V057_ONLY_RETAINED_SUFFIXES) or is_v055_event_param):
                reason = "v0.5.5-only retained state during rollback"
            elif args.rollback_to_v053 and (suffix in (V054_ONLY_RETAINED_SUFFIXES | V055_ONLY_RETAINED_SUFFIXES | V056_ONLY_RETAINED_SUFFIXES | V057_ONLY_RETAINED_SUFFIXES) or is_v055_event_param):
                reason = "post-v0.5.3 retained state during rollback"
            elif args.rollback_to_v052 and (suffix in (V053_ONLY_RETAINED_SUFFIXES | V054_ONLY_RETAINED_SUFFIXES | V055_ONLY_RETAINED_SUFFIXES | V056_ONLY_RETAINED_SUFFIXES | V057_ONLY_RETAINED_SUFFIXES) or is_v053_raw_param or is_v055_event_param):
                reason = "post-v0.5.2 retained state during rollback"
            elif args.rollback_to_v051 and (suffix in (V052_ONLY_RETAINED_SUFFIXES | V053_ONLY_RETAINED_SUFFIXES | V054_ONLY_RETAINED_SUFFIXES | V055_ONLY_RETAINED_SUFFIXES | V056_ONLY_RETAINED_SUFFIXES | V057_ONLY_RETAINED_SUFFIXES) or is_v053_raw_param or is_v055_event_param):
                reason = "post-v0.5.1 retained state during rollback"
            elif not rolling_back and suffix in REMOVED_RETAINED_SUFFIXES:
                reason = "withdrawn retained state"
            elif not rolling_back and not thermal_enabled and suffix in THERMAL_RETAINED_SUFFIXES:
                reason = "thermal metering disabled"
            if reason:
                stale[topic] = {"reason": reason, "payload": payload}

    for topic, reason in orphan_state_candidates.items():
        if topic in retained and topic not in stale:
            stale[topic] = {
                "reason": reason,
                "payload": retained[topic].decode("utf-8", errors="replace"),
            }

    print(f"MQTT retained scanned: {len(retained)}")
    print(f"Stale hnet2mqtt-owned retained topics: {len(stale)}")
    for topic, data in sorted(stale.items()):
        print(f"  {topic}  [{data['reason']}]")

    if args.audit:
        return 1 if stale else 0
    if not stale:
        print("Nothing to tombstone.")
        return 0

    backup_dir = Path(args.backup_dir).expanduser() if args.backup_dir else HERE
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = backup_dir / f"mqtt_gc_backup_{stamp}.json"
    backup.write_text(json.dumps(stale, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Backup: {backup}")

    c = make_client(f"hnet2mqtt_gc_apply_{int(time.time())}")
    if user:
        c.username_pw_set(user, password)
    c.connect(broker, port, 60)
    c.loop_start()
    for topic in sorted(stale):
        info = c.publish(topic, payload=b"", qos=1, retain=True)
        try:
            info.wait_for_publish(timeout=5)
        except TypeError:
            info.wait_for_publish()
    time.sleep(0.2)
    c.loop_stop()
    c.disconnect()
    print(f"Tombstoned: {len(stale)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
