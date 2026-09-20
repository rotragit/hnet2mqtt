#!/usr/bin/env python3
"""Offline structural replay of hnet2mqtt NDJSON captures.

No MQTT connection and no H-NET writes are performed. The tool validates raw frames
and exercises the v0.5.5 decoders, especially OP60/OP65, against capture corpora.
"""
from __future__ import annotations
import argparse
import gzip
import json
from pathlib import Path
from types import SimpleNamespace
from collections import Counter
import sys
import types

try:
    import paho.mqtt.client  # type: ignore  # noqa: F401
except ModuleNotFoundError:
    paho = types.ModuleType("paho")
    paho_mqtt = types.ModuleType("paho.mqtt")
    paho_client = types.ModuleType("paho.mqtt.client")
    class _DummyClient: pass
    class _DummyCallbackAPIVersion: VERSION2 = 2
    paho_client.Client = _DummyClient
    paho_client.CallbackAPIVersion = _DummyCallbackAPIVersion
    paho.mqtt = paho_mqtt
    paho_mqtt.client = paho_client
    sys.modules["paho"] = paho
    sys.modules["paho.mqtt"] = paho_mqtt
    sys.modules["paho.mqtt.client"] = paho_client

from hnet2mqtt import ProtocolEngine, load_yaml, parse_raw_payload, valid_hseries_frame


def iter_files(paths):
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            yield from sorted(p.rglob("*.ndjson"))
            yield from sorted(p.rglob("*.ndjson.gz"))
        elif p.is_file():
            yield p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+", help="NDJSON files or directories")
    ap.add_argument("--config", default=str(Path(__file__).with_name("config.example.yml")))
    args = ap.parse_args()

    cfg = load_yaml(args.config)
    cfg["_config_dir"] = str(Path(args.config).resolve().parent)
    cfg.setdefault("capture", {})["enabled"] = False
    cfg.setdefault("energy", {})["enabled"] = False
    cfg.setdefault("energy", {})["persist_state"] = False
    cfg.setdefault("controller_profile_cache", {})["enabled"] = False
    cfg.setdefault("virtual_remote", {})["firmware_auto_ack"] = False
    cli = SimpleNamespace(remote_system_src=None, system_controller_src=None,
                          passive_seconds=None, force_virtual_remote=False,
                          no_virtual_remote=True, no_active_probe=True, dry_run=True,
                          broker=None, port=None, log_level=None)
    e = ProtocolEngine(cfg, cli)

    totals = Counter()
    op60_variants = Counter()
    op65_variants = Counter()
    errors = []
    per_file = []

    for path in iter_files(args.paths):
        c = Counter()
        if path.suffix == ".gz":
            fh = gzip.open(path, "rt", encoding="utf-8", errors="replace")
        else:
            fh = path.open("r", encoding="utf-8", errors="replace")
        with fh:
            for lineno, line in enumerate(fh, 1):
                try:
                    row = json.loads(line)
                except Exception:
                    c["json_invalid"] += 1
                    continue
                if row.get("kind") != "raw_rx":
                    continue
                c["raw_rx"] += 1
                frame = parse_raw_payload(str(row.get("frame_hex") or row.get("payload") or ""))
                if frame is None:
                    c["parse_invalid"] += 1
                    continue
                if not valid_hseries_frame(frame):
                    c["frame_invalid"] += 1
                    continue
                c["valid"] += 1
                try:
                    if e._is_system_status(frame):
                        e.state.apply_status(frame)
                        c["op61"] += 1
                    elif e._is_system_update(frame):
                        e.state.apply_parameter_update(frame)
                        c["op63"] += 1
                    elif e._is_system_supplemental(frame):
                        e._decode_system_supplemental(frame, source="offline_replay", persist=False)
                        if frame[7] == 0x60:
                            c["op60"] += 1
                            op60_variants[bytes(frame).hex().upper()] += 1
                        elif frame[7] == 0x65:
                            c["op65"] += 1
                            op65_variants[bytes(frame).hex().upper()] += 1
                    elif e._is_aux_status(frame):
                        e._decode_aux_status(frame)
                        c["aux"] += 1
                    elif e._is_idu_feature_update(frame):
                        e.state.apply_idu_feature_update(frame, float(row.get("epoch") or 0.0))
                        c["op90"] += 1
                    elif e._is_idu_odu_energy_request(frame):
                        e._observe_idu_op93(frame, float(row.get("epoch") or 0.0))
                        c["op93"] += 1
                    elif e._is_odu_op94(frame):
                        e._decode_odu_op94(frame, float(row.get("epoch") or 0.0))
                        c["op94"] += 1
                    elif e._is_idu_telemetry(frame):
                        e._decode_idu_telemetry(frame)
                        c["idu"] += 1
                    elif e._is_odu_telemetry(frame):
                        e._decode_odu_telemetry(frame)
                        c["odu"] += 1
                    elif e._is_odu_controller_status(frame):
                        e._decode_odu_controller_status(frame)
                        c["odu_controller"] += 1
                except Exception as exc:
                    c["decode_errors"] += 1
                    if len(errors) < 20:
                        errors.append(f"{path}:{lineno}: {type(exc).__name__}: {exc}")
        totals.update(c)
        per_file.append((path, c))

    print("=== H-NET v0.5.5 offline capture replay ===")
    for path, c in per_file:
        print(f"{path}: raw={c['raw_rx']} valid={c['valid']} invalid={c['frame_invalid']+c['parse_invalid']} "
              f"61={c['op61']} 63={c['op63']} 90={c['op90']} 93={c['op93']} 94={c['op94']} "
              f"60={c['op60']} 65={c['op65']} errors={c['decode_errors']}")
    print("--- totals ---")
    print(dict(totals))
    print(f"OP60 unique={len(op60_variants)} counts={list(op60_variants.values())}")
    print(f"OP65 unique={len(op65_variants)} counts={list(op65_variants.values())}")
    print("installation:", json.dumps({k: e.service_presence(k) for k in ("cycle1","cycle2","dhw","pool")}, sort_keys=True))
    print("controller_configuration:", json.dumps(e.controller_configuration, sort_keys=True))
    print("controller_limits:", json.dumps(e.controller_limits, sort_keys=True))
    print("feature_state:", json.dumps({k: e.state.values.get(k) for k in ("quiet_mode_enabled", "night_mode_enabled", "auto_heat_enabled")}, sort_keys=True))
    print("controller_datetime:", e.telemetry.get("energy", {}).get("electrical_bucket_datetime"))
    if errors:
        print("--- decode errors ---")
        print("\n".join(errors))
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
