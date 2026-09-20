#!/usr/bin/env python3
"""Print experimental thermal totals when thermal metering was explicitly enabled.

The report does not validate flow scaling or COP.
"""
import argparse
import json
from datetime import date
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state-file", default="./hnet2mqtt_energy.json")
    ap.add_argument("--day", default=date.today().isoformat())
    ap.add_argument("--controller-electric-kwh", type=float, default=None,
                    help="Daily electrical input energy shown by the controller")
    args = ap.parse_args()
    p = Path(args.state_file).expanduser()
    if not p.exists():
        raise SystemExit(f"state file not found: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    d = data.get("days", {}).get(args.day)
    if not d:
        raise SystemExit(f"no energy data for {args.day}")
    delivered = float(d.get("delivered_kwh", 0.0))
    print(f"day: {args.day}")
    print(f"thermal delivered candidate: {delivered:.3f} kWh")
    print(f"thermal net candidate:       {float(d.get('net_kwh', 0.0)):.3f} kWh")
    for k, v in sorted(d.get("services", {}).items()):
        print(f"  {k:8s}: {float(v):.3f} kWh")
    if args.controller_electric_kwh is not None:
        e = args.controller_electric_kwh
        if e <= 0:
            raise SystemExit("controller electrical kWh must be > 0")
        print(f"controller electrical input: {e:.3f} kWh")
        print(f"thermal/electrical ratio candidate: {delivered/e:.3f}")
        print("(This ratio is only an effective COP candidate while flow scaling is unverified.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
