#!/usr/bin/env python3
"""Validate captured Hi-Mit AUX polling sequences without MQTT or bus writes."""
from __future__ import annotations

import argparse
import io
import json
import statistics
import zipfile
from pathlib import Path


POLL = "2F000ACAA001016C000C"


def ndjson_streams(path: Path):
    if path.suffix.lower() == ".zip":
        archive = zipfile.ZipFile(path)
        try:
            for name in sorted(n for n in archive.namelist() if n.endswith(".ndjson")):
                with archive.open(name) as raw:
                    yield f"{path.name}:{name}", io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
        finally:
            archive.close()
    elif path.is_dir():
        for child in sorted(path.rglob("*.ndjson")):
            yield str(child), child.open("r", encoding="utf-8", errors="replace")
    else:
        yield str(path), path.open("r", encoding="utf-8", errors="replace")


def raw_rows(handle):
    for line in handle:
        try:
            row = json.loads(line)
        except (TypeError, ValueError):
            continue
        if row.get("kind") != "raw_rx" or not row.get("valid", True):
            continue
        frame = str(row.get("frame_hex", "")).replace(" ", "").upper()
        try:
            epoch = float(row["epoch"])
        except (KeyError, TypeError, ValueError):
            continue
        yield epoch, frame


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", help="NDJSON capture, directory, or ZIP")
    args = parser.parse_args()

    complete = 0
    polls = 0
    controller_acks = 0
    statuses = 0
    remote_acks = 0
    response_ms = []
    remote_ack_ms = []
    intervals = []
    dhw_values = []
    anomalies = []

    for raw_path in args.paths:
        for label, handle in ndjson_streams(Path(raw_path)):
            try:
                pending = None
                previous_poll = None
                for epoch, frame in raw_rows(handle):
                    if frame == POLL:
                        polls += 1
                        if previous_poll is not None:
                            intervals.append(epoch - previous_poll)
                        previous_poll = epoch
                        if pending is not None:
                            anomalies.append(f"{label}: new AUX poll before prior sequence completed")
                        pending = {"poll": epoch, "controller_ack": None, "status": None}
                        continue
                    if pending is None:
                        continue
                    if epoch - pending["poll"] > 2.0:
                        anomalies.append(f"{label}: AUX sequence timed out after poll")
                        pending = None
                        continue
                    if frame == "7906" and pending["controller_ack"] is None:
                        controller_acks += 1
                        pending["controller_ack"] = epoch
                        continue
                    if frame.startswith("7900") and len(frame) >= 96 and frame[14:16] == "6C":
                        statuses += 1
                        pending["status"] = epoch
                        response_ms.append((epoch - pending["poll"]) * 1000.0)
                        try:
                            dhw_values.append(int(frame[70:72], 16))
                        except ValueError:
                            pass
                        continue
                    if frame == "2F06" and pending["status"] is not None:
                        remote_acks += 1
                        remote_ack_ms.append((epoch - pending["status"]) * 1000.0)
                        if pending["controller_ack"] is not None:
                            complete += 1
                        else:
                            anomalies.append(f"{label}: AUX status lacked controller ACK")
                        pending = None
                if pending is not None:
                    anomalies.append(f"{label}: capture ended with incomplete AUX sequence")
            finally:
                handle.close()

    print("=== H-NET v0.5.6 AUX sequence replay ===")
    print(f"polls={polls} controller_acks={controller_acks} statuses={statuses} remote_acks={remote_acks}")
    print(f"complete_sequences={complete}")
    if response_ms:
        print(f"poll_to_status_ms median={statistics.median(response_ms):.3f} max={max(response_ms):.3f}")
    if remote_ack_ms:
        print(f"status_to_remote_ack_ms median={statistics.median(remote_ack_ms):.3f} max={max(remote_ack_ms):.3f}")
    if intervals:
        normal = [value for value in intervals if value < 30.0]
        if normal:
            print(f"poll_interval_s median={statistics.median(normal):.3f}")
    if dhw_values:
        print(f"dhw_temperature_c min={min(dhw_values)} max={max(dhw_values)} samples={len(dhw_values)}")
    completion_rate = (complete / polls * 100.0) if polls else 0.0
    print(f"completion_rate={completion_rate:.2f}%")
    if anomalies:
        # Historical captures include known dropped/corrupt serial records. They
        # remain useful for determining the dominant sequence and timing.
        print(f"capture_anomalies={len(anomalies)}")
        for anomaly in anomalies[:10]:
            print(f"  {anomaly}")
    if not polls or completion_rate < 95.0 or not response_ms or statistics.median(response_ms) > 250.0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
