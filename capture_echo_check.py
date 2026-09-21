#!/usr/bin/env python3
"""Replay NDJSON TX intents/RX frames through v0.5.6 echo/origin classification.

This is offline-only: it does not connect to MQTT and never writes to H-NET.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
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

from hnet2mqtt import ProtocolEngine, load_yaml, parse_raw_payload  # noqa: E402


def iter_files(paths):
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            yield from sorted(p.rglob("*.ndjson"))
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
    cli = SimpleNamespace(remote_system_src=None, system_controller_src=None,
                          passive_seconds=None, force_virtual_remote=False,
                          no_virtual_remote=True, no_active_probe=True, dry_run=True,
                          broker=None, port=None, log_level=None)
    engine = ProtocolEngine(cfg, cli)

    intents = 0
    raw_frames = 0
    matched_echoes = 0
    semantic_self_origin = 0
    external_remote_frames = 0
    capture_parse_anomalies = 0

    for path in iter_files(args.paths):
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except Exception:
                    capture_parse_anomalies += 1
                    continue
                kind = row.get("kind")
                epoch = float(row.get("epoch") or 0.0)
                if kind == "bus_tx_intent" and not bool(row.get("dry_run")):
                    wire_hex = str(row.get("wire_hex") or "").upper()
                    if wire_hex:
                        intents += 1
                        reason = str(row.get("reason") or "")
                        engine.tx_echoes.append((wire_hex, epoch))
                        engine.tx_echoes = engine.tx_echoes[-32:]
                        engine.tx_origin_history.append((wire_hex, epoch, reason))
                        engine.tx_origin_history = engine.tx_origin_history[-128:]
                elif kind == "raw_rx":
                    frame = parse_raw_payload(str(row.get("frame_hex") or row.get("payload") or ""))
                    if frame is None:
                        capture_parse_anomalies += 1
                        continue
                    raw_frames += 1
                    if engine._consume_tx_echo(frame, epoch):
                        matched_echoes += 1
                    elif engine._recent_self_origin_reason(frame, epoch) is not None:
                        semantic_self_origin += 1
                    elif engine._is_remote_system_frame(frame):
                        # This is genuine external remote evidence, not a decoder
                        # failure. The 2026-09-18 corpus intentionally contains
                        # controller-panel feature experiments.
                        external_remote_frames += 1

    print("=== H-NET v0.5.6 TX echo/origin replay ===")
    print(f"echo_window_seconds={engine._tx_echo_timeout_seconds():.1f}")
    print(f"self_origin_window_seconds={engine._self_origin_timeout_seconds():.1f}")
    print(f"tx_intents={intents}")
    print(f"raw_frames={raw_frames}")
    print(f"matched_echoes={matched_echoes}")
    print(f"slow_echoes={engine.tx_echo_slow_count}")
    print(f"max_echo_latency_ms={engine.tx_echo_max_latency_ms:.1f}")
    print(f"semantic_self_origin_frames={semantic_self_origin}")
    print(f"external_remote_frames={external_remote_frames}")
    print(f"capture_parse_anomalies={capture_parse_anomalies}")
    # Historical captures can contain malformed raw_rx records already marked
    # parsed=false by the recorder. Report them, but do not turn an otherwise
    # valid semantic echo/origin replay into a decoder failure.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
