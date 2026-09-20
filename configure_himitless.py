#!/usr/bin/env python3
"""Patch an existing hnet2mqtt config for the validated Hi-Mit-less 0x29/0x49 setup."""
from __future__ import annotations
import argparse
from pathlib import Path
import shutil
import time
import yaml


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("config", nargs="?", default="config.yml")
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args()
    path = Path(args.config)
    if not path.exists():
        raise SystemExit(f"config not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise SystemExit("config root must be a mapping")

    if not args.no_backup:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        backup = path.with_name(path.name + f".before_himitless_{stamp}")
        shutil.copy2(path, backup)
        print(f"backup: {backup}")

    addresses = data.setdefault("addresses", {})
    addresses["remote_system"] = 0x29
    addresses["system_controller"] = 0x49

    learning = data.setdefault("learning", {})
    learning["passive_seconds"] = 5

    virtual = data.setdefault("virtual_remote", {})
    virtual["enabled"] = True
    virtual["absence_confirm_seconds"] = 10
    virtual["firmware_auto_ack"] = True
    virtual["mqtt_ack_experimental"] = False
    virtual.setdefault("keepalive_interval", 30)
    virtual.setdefault("status_poll_interval", 60)
    virtual.setdefault("min_tx_gap", 1.0)

    control = data.setdefault("control", {})
    control["enabled"] = True
    tx = control.setdefault("transaction", {})
    tx["always_refresh_before_write"] = True
    tx.setdefault("max_status_age_seconds", 5.0)
    tx["refresh_wait_timeout"] = 5.0
    tx["post_status_chain_settle_seconds"] = 0.15

    # Known installation fact from the validated setup; do not infer absence by silence.
    installation = data.setdefault("installation", {})
    services = installation.setdefault("services", {})
    services["pool"] = False

    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    print(f"updated: {path}")
    print("remote_system=0x29 system_controller=0x49 firmware_auto_ack=true control.enabled=true pool=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
