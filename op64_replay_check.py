#!/usr/bin/env python3
"""Offline OP64 Energy Data Output replay/checker for raw P1P2MQTT logs."""
from __future__ import annotations
import argparse
from collections import defaultdict
from datetime import datetime
from pathlib import Path


def parse_hex(raw: str):
    raw = raw.strip().replace(" ", "")
    try:
        return [int(raw[i:i+2], 16) for i in range(0, len(raw), 2)] if raw and len(raw) % 2 == 0 else None
    except ValueError:
        return None


def valid(f):
    if not f or len(f) < 4 or f[2] != len(f):
        return False
    c = 0
    for b in f[1:-1]:
        c ^= b
    return c == f[-1]


def is_op64(f):
    return len(f) == 34 and f[1] == 0x00 and f[3:8] == [0x01, 0x01, 0x01, 0x00, 0x64]


def decode_dt(raw):
    b0, b1, b2, b3 = raw
    y = 2000 + (b0 & 0x7F)
    m = ((b0 >> 7) << 3) | (b1 & 0x07)
    d = (b1 >> 3) & 0x1F
    h = b2 & 0x1F
    minute = b3 & 0x3F
    try:
        return datetime(y, m, d, h, minute).strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    args = ap.parse_args()
    unique = {}
    duplicates = 0
    malformed = 0
    for name in args.logs:
        for line in Path(name).read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" not in line:
                continue
            f = parse_hex(line.rsplit(":", 1)[-1])
            if not valid(f) or not is_op64(f):
                continue
            dt = decode_dt(f[8:12])
            if dt is None:
                malformed += 1
                continue
            value = int(f[16])
            key = (dt, value)
            if key in unique:
                duplicates += 1
            else:
                unique[key] = True
    by_day = defaultdict(list)
    for dt, raw in sorted(unique):
        by_day[dt[:10]].append((dt, raw))
    print("=== hnet2mqtt v0.5.6 OP64 replay ===")
    print(f"unique_buckets={len(unique)} duplicates={duplicates} malformed_datetime={malformed}")
    for day, rows in sorted(by_day.items()):
        total_raw = sum(raw for _, raw in rows)
        print(f"{day}: buckets={len(rows)} raw_sum={total_raw} output_kwh={total_raw * 0.1:.1f}")
        nz = [(dt, raw) for dt, raw in rows if raw]
        print("  nonzero=" + ", ".join(f"{dt[11:]}={raw}" for dt, raw in nz))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
