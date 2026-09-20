#!/usr/bin/env python3
"""Streaming summary for hnet2mqtt v0.4.3 NDJSON capture files."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Iterable


def iter_paths(patterns: Iterable[str]):
    seen = set()
    for item in patterns:
        p = Path(item).expanduser()
        matches = sorted(p.parent.glob(p.name)) if any(ch in p.name for ch in '*?[') else [p]
        for path in matches:
            if path.is_file() and path not in seen:
                seen.add(path)
                yield path


def main() -> int:
    ap = argparse.ArgumentParser(description="Summarize hnet2mqtt NDJSON capture files")
    ap.add_argument('files', nargs='+', help='Capture files or shell-expanded/glob patterns')
    args = ap.parse_args()

    total = Counter()
    topics = Counter()
    first_ts = None
    last_ts = None
    invalid_raw = 0
    bad_json = 0
    total_bytes = 0
    paths = list(iter_paths(args.files))
    if not paths:
        ap.error('no capture files found')

    for path in paths:
        total_bytes += path.stat().st_size
        with path.open('r', encoding='utf-8', errors='replace') as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    bad_json += 1
                    continue
                kind = str(row.get('kind', 'unknown'))
                total[kind] += 1
                ts = row.get('ts')
                if ts:
                    first_ts = ts if first_ts is None or ts < first_ts else first_ts
                    last_ts = ts if last_ts is None or ts > last_ts else last_ts
                topic = row.get('topic')
                if topic:
                    topics[str(topic)] += 1
                if kind == 'raw_rx' and row.get('valid') is False:
                    invalid_raw += 1

    print(f"files: {len(paths)}")
    print(f"bytes: {total_bytes}")
    print(f"first: {first_ts}")
    print(f"last:  {last_ts}")
    print(f"bad_json_lines: {bad_json}")
    print(f"invalid_raw_frames: {invalid_raw}")
    print("events:")
    for kind, count in total.most_common():
        print(f"  {kind}: {count}")
    print("top_topics:")
    for topic, count in topics.most_common(20):
        print(f"  {count:8d}  {topic}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
