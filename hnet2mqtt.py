#!/usr/bin/env python3
"""Hisense H-NET <-> MQTT protocol engine for Arnold-n P1P2MQTT bridges.

Focus of v0.4:
- passive address/role learning
- active discovery when no Hi-Mit remote is present
- decoding System Controller status/update frames (OP 0x61/0x63, SUB-OP 0x3E)
- MQTT state publication and Home Assistant MQTT discovery
- remote command generation for cycle/mode/setpoint/room controls
- configurable/overridable Hi-Mit source addresses
- inferred active service (DHW/Cycle1/Cycle2/Pool) with explicit confidence
- canonical AUX water-flow and WP1 PWM-command publication; legacy AUX aliases removed
- paired OP93/OP94 interval diagnostics and explicitly-candidate native electrical energy/power telemetry
- thermal integration is opt-in until fast inlet/outlet temperatures are identified
- thread-safe state/control handling and stricter pre-write freshness checks
- internal daily-rotated NDJSON capture of raw bus RX, decoded MQTT publishes and TX intents
- firmware-local H-NET ACK awareness for Hi-Mit-free operation
- queued fresh-status-before-write flow suitable for Home Assistant controls
- decoded System Controller OP 0x60 installation topology and OP 0x65 controller limits
- persistent OP60/OP65 profile cache so rare configuration frames survive daemon restarts
- v0.5.3 full OP61 parameter 0..37 capture, arbitrary OP63 raw IDs and write-preservation guard
- v0.5.4 controller date/time decode, OP90 Quiet/Night observation, Auto Heat/ECO state, and stronger self-origin filtering
- v0.5.5 sparse IDU/ODU parameter events, corrected AUX flow semantics, native 0x0A thermal-output candidate, and model-aware residual electrical/COP estimation
- v0.5.6 native OP64 Output-energy buckets (0.1 kWh/raw), persistent daily thermal totals, and OP64-based COP
- v0.5.7 cross-installation telemetry corrections, confirmed DHW/PHEX/flow semantics, and withdrawal of 0x0A/F2 liquid candidates

The bridge is expected to run H_SERIES firmware and expose raw bus traffic on
P1P2/R/P1P2MQTT/bridge0 and writes on P1P2/W.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import signal
import sys
import time
import threading
from datetime import datetime
from zoneinfo import ZoneInfo
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml
import paho.mqtt.client as mqtt

VERSION = "0.5.7"

HEX_LINE_RE = re.compile(r":\s*([0-9A-Fa-f]+)\s*$")
ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")

PARAM_NAMES = {
    0: "write_lock1",
    1: "mode_raw",
    2: "cycle_mode_raw",
    3: "cycle1_setpoint",
    4: "cycle2_setpoint",
    5: "dhw_setpoint",
    6: "pool_setpoint",
    7: "error_code",
    8: "param_8",
    9: "write_lock2",
    10: "cycle1_room1_setpoint",
    11: "cycle1_room2_setpoint",
    12: "cycle1_room3_setpoint",
    13: "cycle1_room4_setpoint",
    14: "cycle2_room1_setpoint",
    15: "cycle2_room2_setpoint",
    16: "cycle2_room3_setpoint",
    17: "cycle2_room4_setpoint",
    18: "room_enable_raw",
    19: "room_eco_mode_raw",
    20: "dhw_status_raw",
    21: "pump_status_raw",
    22: "water_pump_config_raw",
    # 0x61 carries 38 parameter bytes (0..37). 23..37 are intentionally
    # retained as raw until controlled experiments establish semantics.
    **{param_id: f"param_{param_id}_raw" for param_id in range(23, 38)},
}

MODE_BITS = {"AUTO": 0x04, "COOL": 0x08, "HEAT": 0x40}

# Remote Command CYCLE ENABLE byte (1-based bit numbering used in the protocol notes):
# bit 1=C1, bit 2=C2, bit 3=DHW, bit 4=POOL.
CYCLE_ENABLE_C1 = 0x01
CYCLE_ENABLE_C2 = 0x02
CYCLE_ENABLE_DHW = 0x04
CYCLE_ENABLE_POOL = 0x08

# Candidate monobloc energy profiles. These are engineering aids, not protocol
# truths. Explicit config values always override profile values. Split systems
# are intentionally out of scope for model-specific residual-load profiles.
MONOBLOC_PROFILES: Dict[str, Dict[str, Any]] = {
    "AHZ-044HCDS1": {
        "fan_model": "ZWB278D04A",
        "fan_nominal_w": 102.0,
        "fan_nominal_rpm": 920.0,
        "pump_model": "Para 25-130/9-87/IPWM1-3",
        "pump_nominal_max_w": 87.0,
        # Empirical whole-unit residual states measured on the reference unit.
        "standby_w": 8.0,
        "circulation_w": 99.0,
        "fan_fallback_w": 82.0,
    },
}

SERVICE_KEYS = ("cycle1", "cycle2", "dhw", "pool")
SERVICE_LABELS = {"cycle1": "Cycle 1", "cycle2": "Cycle 2", "dhw": "DHW", "pool": "Pool"}

# Retained state is deliberately cleared on the first MQTT connection of every
# process. These are observations, not durable configuration: after a restart
# an old value must not look current merely because global availability is back.
STATE_FIELDS = set(PARAM_NAMES.values()) | {
    "mode", "cycle1_enabled", "cycle2_enabled", "dhw_enabled", "pump_running",
    "controller_locked", "dhw_target_reached_candidate",
    "cycle_mode_pump_enable_candidate",
    "cycle1_water_eco_enabled", "cycle2_water_eco_enabled",
    "auto_heat_enabled", "quiet_mode_enabled", "night_mode_enabled",
    "quiet_mode_raw", "night_mode_raw",
    *(f"cycle{cycle}_room{room}_enabled" for cycle in (1, 2) for room in range(1, 5)),
}

TELEMETRY_FIELDS = {
    "system": {
        "last_opcode_raw", "last_frame_length", "op60_payload_hex",
        "op60_seen_count", "op65_payload_hex", "op65_seen_count",
    },
    "aux": {
        "water_temperature", "tow2_temperature_candidate", "tow3_temperature_candidate",
        "water_setpoint_heat", "field30_raw", "field31_raw", "water_setpoint_cool",
        "field33_raw", "field34_raw", "dhw_temperature", "field36_raw", "field37_raw",
        "wp1_pwm_command_percent", "field39_raw",
        "water_flow_raw", "water_flow_m3h_approx", "unknown1", "unknown2",
        "unknown3", "field44_raw", "field45_raw", "field46_raw",
        *(f"cycle{cycle}_room{room}_{suffix}" for cycle in (1, 2) for room in range(1, 5)
          for suffix in ("temperature", "setpoint")),
    },
    "idu": {
        "message_type_raw", "water_out_temperature_candidate", "water_setpoint_heat",
        "field12_raw", "field13_raw", "water_setpoint_cool", "field15_raw",
        "ambient_temperature_candidate", "field17_raw", "requested_pump_pwm_raw",
        "field19_raw", "water_flow_raw", "water_flow_m3h_approx", "cycle_state_raw", "field29_raw", "field30_raw",
        "idu_mode_raw", "idu_configuration_raw", "water_setpoint",
        "gas_temperature_candidate", "field14_raw", "liquid_temperature_candidate",
        "phex_out_temperature_candidate", "water_inlet_temperature_candidate",
        "gas_temperature", "liquid_temperature", "dhw_temperature", "phex_out_temperature", "water_inlet_temperature",
        "active_water_target", "thermal_output_0a_raw",
        *(f"event_param_{i:02X}_raw" for i in range(256)),
        *(f"field{i}_raw" for i in range(18, 27)),
    },
    "odu": {
        "message_type_raw", "subtype_raw", "outdoor_temperature",
        "evap_gas_temperature", "discharge_temperature",
        "compressor_frequency_hz",
        "compressor_current_a", "evo_percent",
        "odu_event_param_0F_raw", "odu_event_compressor_frequency_hz",
        *(f"event_param_{i:02X}_raw" for i in range(256)),
        *(f"field{i}_raw" for i in range(20, 27)),
        *(f"field{i}_raw" for i in range(28, 35)),
        "op94_value_raw", "op94_payload_hex", "op94_seen_count",
    },
    "odu_controller": {"op_raw", *(f"field{i:02d}_raw" for i in range(8, 47))},
}

DERIVED_FIELDS = {
    "active_service_candidate", "active_service_confidence", "active_service_reason",
    "thermal_direction_candidate", "cycle1_active_candidate", "cycle2_active_candidate",
    "dhw_heating_candidate", "pool_active_candidate", "pool_enabled_commanded_candidate",
}

ENERGY_FIELDS = {
    "valid", "flow_candidate_l_min", "flow_source_candidate", "delta_t_candidate_c",
    "thermal_power_candidate_kw", "thermal_power_abs_candidate_kw",
    "thermal_energy_today_candidate_kwh", "thermal_energy_net_today_candidate_kwh",
    "thermal_energy_total_candidate_kwh", "dhw_thermal_energy_today_candidate_kwh",
    "cycle1_thermal_energy_today_candidate_kwh", "cycle2_thermal_energy_today_candidate_kwh",
    "pool_thermal_energy_today_candidate_kwh", "unknown_thermal_energy_today_candidate_kwh",
    "electrical_energy_interval_candidate_wh", "electrical_power_avg_candidate_w",
    "electrical_bucket_datetime", "op94_candidate_valid", "daily_json",
    "electrical_energy_op94_today_candidate_kwh",
    "electrical_energy_circulation_today_estimate_kwh",
    "electrical_energy_standby_today_estimate_kwh",
    "electrical_energy_fan_today_estimate_kwh",
    "electrical_energy_corrected_today_candidate_kwh",
    "residual_electrical_power_estimate_w", "fan_power_estimate_w",
    "candidate_energy_json",
    "thermal_output_interval_raw", "thermal_output_interval_kwh",
    "thermal_output_bucket_datetime", "thermal_output_today_from_intervals_kwh",
    "thermal_output_native_json", "cop_native_op94_candidate",
    "cop_native_corrected_candidate",
}

# Retained topics/entities published by 0.5.0 whose semantics were withdrawn in
# 0.5.1 after comparison with an independent whole-heat-pump electricity meter.
LEGACY_V050_RETAINED_TOPICS = (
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
    "telemetry/aux/water_pump_speed_raw",
    "telemetry/aux/water_flow_raw",
    "telemetry/aux/water_flow_l_min",
)


class ConfigError(RuntimeError):
    pass


class CaptureRecorder:
    """Append-only daily NDJSON capture.

    The recorder is deliberately independent of MQTT so a complete reverse-
    engineering trace survives even when no external mosquitto_sub is running.
    Files are rotated at local midnight and appended to after process restarts.
    """

    def __init__(self, config: Dict[str, Any], config_dir: str, logger: logging.Logger):
        self.cfg = config if isinstance(config, dict) else {}
        self.log = logger
        self.enabled = bool(self.cfg.get("enabled", True))
        directory = Path(str(self.cfg.get("directory", "./captures"))).expanduser()
        if not directory.is_absolute():
            directory = Path(config_dir) / directory
        self.directory = directory.resolve()
        self.file_prefix = str(self.cfg.get("file_prefix", "hnet_capture")).strip() or "hnet_capture"
        tz_name = str(self.cfg.get("timezone", "Europe/Rome"))
        try:
            self.tz = ZoneInfo(tz_name)
        except Exception:
            self.log.warning("Invalid capture timezone %s; falling back to local system time", tz_name)
            self.tz = datetime.now().astimezone().tzinfo
        self.include_raw_bus = bool(self.cfg.get("include_raw_bus", True))
        self.include_decoded_mqtt = bool(self.cfg.get("include_decoded_mqtt", True))
        self.include_commands = bool(self.cfg.get("include_commands", True))
        self.include_discovery = bool(self.cfg.get("include_discovery", False))
        self.flush_each_event = bool(self.cfg.get("flush_each_event", True))
        self.fsync_interval_seconds = max(0.0, float(self.cfg.get("fsync_interval_seconds", 30)))
        self._lock = threading.RLock()
        self._fh: Optional[Any] = None
        self._day = ""
        self._path: Optional[Path] = None
        self._last_fsync_at = 0.0
        self.events_written = 0
        self.write_errors = 0
        self.last_error = ""
        self._last_error_log_at = 0.0

    def _now(self) -> datetime:
        return datetime.now(self.tz)

    def _path_for_day(self, day: str) -> Path:
        return self.directory / f"{self.file_prefix}_{day}.ndjson"

    def _close_file(self) -> None:
        if self._fh is None:
            return
        try:
            self._fh.flush()
            os.fsync(self._fh.fileno())
        except Exception:
            pass
        try:
            self._fh.close()
        except Exception:
            pass
        self._fh = None

    def _ensure_open(self, now: datetime) -> None:
        day = now.date().isoformat()
        if self._fh is not None and self._day == day:
            return
        self._close_file()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._day = day
        self._path = self._path_for_day(day)
        self._fh = self._path.open("a", encoding="utf-8", buffering=1)
        self._last_fsync_at = time.monotonic()

    def _record_error(self, exc: Exception) -> None:
        self.write_errors += 1
        self.last_error = str(exc)
        now = time.monotonic()
        if now - self._last_error_log_at >= 60.0:
            self.log.error("Capture write failed: %s", exc)
            self._last_error_log_at = now
        self._close_file()

    def write(self, kind: str, **fields: Any) -> None:
        if not self.enabled:
            return
        now_dt = self._now()
        record: Dict[str, Any] = {
            "ts": now_dt.isoformat(timespec="milliseconds"),
            "epoch": round(now_dt.timestamp(), 6),
            "kind": str(kind),
            "app_version": VERSION,
        }
        record.update(fields)
        line = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            try:
                self._ensure_open(now_dt)
                assert self._fh is not None
                self._fh.write(line + "\n")
                self.events_written += 1
                if self.flush_each_event:
                    self._fh.flush()
                mono = time.monotonic()
                if self.fsync_interval_seconds == 0 or mono - self._last_fsync_at >= self.fsync_interval_seconds:
                    self._fh.flush()
                    os.fsync(self._fh.fileno())
                    self._last_fsync_at = mono
            except Exception as exc:
                self._record_error(exc)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            if self.enabled:
                today = self._now().date().isoformat()
                path = self._path if self._path is not None and self._day == today else self._path_for_day(today)
            else:
                path = None
            size = None
            if path is not None:
                try:
                    size = path.stat().st_size
                except OSError:
                    size = 0
            return {
                "enabled": self.enabled,
                "directory": str(self.directory),
                "current_file": None if path is None else str(path),
                "events_written_this_process": self.events_written,
                "current_file_bytes": size,
                "write_errors": self.write_errors,
                "last_error": self.last_error or None,
                "rotation": "daily",
                "format": "ndjson",
            }

    def close(self) -> None:
        with self._lock:
            self._close_file()


def _env_substitute(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        default = match.group(2)
        if name in os.environ:
            return os.environ[name]
        return "" if default is None else default

    return ENV_RE.sub(repl, text)


def load_yaml(path: str) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"Configuration file not found: {path}")
    data = yaml.safe_load(_env_substitute(p.read_text(encoding="utf-8")))
    return data or {}


def parse_addr(value: Any, allow_auto: bool = True) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, int):
        if 0 <= value <= 0xFF:
            return value
        raise ConfigError(f"Address out of range: {value}")
    s = str(value).strip()
    if allow_auto and s.lower() in {"auto", "none", "null", ""}:
        return None
    try:
        n = int(s, 0)
    except ValueError as exc:
        raise ConfigError(f"Invalid address: {value}") from exc
    if not 0 <= n <= 0xFF:
        raise ConfigError(f"Address out of range: {value}")
    return n


def parse_presence(value: Any) -> Optional[bool]:
    """Parse installation service presence. None means auto/unknown."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"auto", "unknown", "none", "null", ""}:
        return None
    if text in {"true", "yes", "on", "present", "1"}:
        return True
    if text in {"false", "no", "off", "absent", "0"}:
        return False
    raise ConfigError(f"Invalid installation presence value: {value!r}")


def frame_hex(frame: Iterable[int]) -> str:
    return "".join(f"{b:02X}" for b in frame)


def hseries_checksum(payload_without_checksum: Iterable[int]) -> int:
    """XOR all bytes except the source byte (H_SERIES rule used by Arnold firmware)."""
    data = list(payload_without_checksum)
    c = 0
    for b in data[1:]:
        c ^= b
    return c & 0xFF


def with_hseries_checksum(payload: List[int]) -> List[int]:
    """Return the on-wire frame. ACK frames SRC,06 do not get an XOR byte."""
    if len(payload) == 2 and payload[1] == 0x06:
        return list(payload)
    return list(payload) + [hseries_checksum(payload)]


def parse_raw_payload(payload: str) -> Optional[List[int]]:
    """Parse Arnold raw MQTT output or a bare hexadecimal frame."""
    text = payload.strip()
    m = HEX_LINE_RE.search(text)
    if m:
        text = m.group(1)
    else:
        text = re.sub(r"\s+", "", text)
        if text.startswith("W"):
            text = text[1:]
    if not text or len(text) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", text):
        return None
    return [int(text[i : i + 2], 16) for i in range(0, len(text), 2)]


def valid_hseries_frame(frame: List[int]) -> bool:
    if len(frame) == 2:
        return frame[1] == 0x06
    if len(frame) < 4:
        return False
    if frame[2] != len(frame):
        return False
    return hseries_checksum(frame[:-1]) == frame[-1]


@dataclass
class RoleInfo:
    address: Optional[int] = None
    source: str = "unknown"
    confidence: int = 0
    seen_count: int = 0
    last_seen: float = 0.0


@dataclass
class ControlTransaction:
    txid: int
    command: str
    requested_payload: str
    changes: Dict[str, Any]
    base_state: Dict[str, Any]
    started_at: float
    controller_addr: Optional[int]
    phase: str = "command_sent"
    command_ack: bool = False
    target_confirmed: bool = False
    unlock_ack: bool = False
    unlock_sent_at: float = 0.0
    unlock_retries: int = 0
    last_controller_event_at: float = 0.0
    result: str = "running"
    error: str = ""

    def jsonable(self) -> Dict[str, Any]:
        d = asdict(self)
        d["controller_addr_hex"] = None if self.controller_addr is None else f"0x{self.controller_addr:02X}"
        return d


class AddressBook:
    """Learn protocol roles instead of assuming fixed bus addresses."""

    def __init__(self, configured: Dict[str, Optional[int]], fallbacks: Dict[str, Optional[int]]):
        self.roles: Dict[str, RoleInfo] = {}
        self.locked: set[str] = set()
        for role in sorted(set(configured) | set(fallbacks)):
            if configured.get(role) is not None:
                self.roles[role] = RoleInfo(configured[role], "configured", 100)
                self.locked.add(role)
            elif fallbacks.get(role) is not None:
                self.roles[role] = RoleInfo(fallbacks[role], "fallback_alessio", 40)
            else:
                self.roles[role] = RoleInfo()

    def get(self, role: str) -> Optional[int]:
        return self.roles.get(role, RoleInfo()).address

    def learn(self, role: str, addr: int, source: str, confidence: int, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        info = self.roles.setdefault(role, RoleInfo())
        if role in self.locked and info.address != addr:
            return False
        # Never replace an already learned address with a different address at
        # equal confidence. On a busy H-NET bus an unrelated ACK may arrive while
        # another transaction is pending; equal-confidence replacement caused
        # role flapping in offline captures. Fallback values are intentionally
        # weak and may always be superseded by observed signatures.
        if info.address is not None and info.address != addr and info.source != "fallback_alessio":
            if confidence <= info.confidence:
                return False
        changed = info.address != addr or confidence > info.confidence or info.source == "fallback_alessio"
        if changed and (confidence >= info.confidence or info.source == "fallback_alessio"):
            info.address = addr
            info.source = source
            info.confidence = confidence
        if info.address == addr:
            info.seen_count += 1
            info.last_seen = now
        return changed

    def touch(self, role: str, addr: int, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        info = self.roles.setdefault(role, RoleInfo())
        if info.address == addr:
            info.seen_count += 1
            info.last_seen = now

    def as_jsonable(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for role, info in self.roles.items():
            d = asdict(info)
            d["address_hex"] = None if info.address is None else f"0x{info.address:02X}"
            out[role] = d
        return out


class HNetState:
    def __init__(self) -> None:
        self.values: Dict[str, Any] = {}
        self.last_status_at: float = 0.0
        self.last_update_at: float = 0.0
        self.last_feature_update_at: float = 0.0

    def apply_status(self, frame: List[int], now: Optional[float] = None) -> Dict[str, Any]:
        now = time.monotonic() if now is None else now
        if len(frame) != 48 or frame[7] != 0x61 or frame[8] != 0x3E:
            raise ValueError("Not a System Controller status frame")
        changed: Dict[str, Any] = {}
        # OP61 has bytes for parameter IDs 0..37. Older releases stopped at
        # ID 22 and silently discarded the final 15 bytes, which are valuable
        # reverse-engineering evidence for Hi-Therma features not yet mapped.
        for param_id in range(38):
            idx = 9 + param_id
            if idx >= len(frame) - 1:
                break
            self._set(PARAM_NAMES.get(param_id, f"param_{param_id}_raw"), frame[idx], changed)
        self.last_status_at = now
        self.last_update_at = now
        self._derive(changed)
        return changed

    def apply_parameter_update(self, frame: List[int], now: Optional[float] = None) -> Dict[str, Any]:
        now = time.monotonic() if now is None else now
        if len(frame) < 12 or frame[7] != 0x63 or frame[8] != 0x3E:
            raise ValueError("Not a System Controller parameter update")
        changed: Dict[str, Any] = {}
        data = frame[9:-1]
        if len(data) % 2:
            raise ValueError("Odd parameter update payload")
        for i in range(0, len(data), 2):
            param_id, value = data[i], data[i + 1]
            name = PARAM_NAMES.get(param_id, f"param_{param_id}_raw")
            self._set(name, value, changed)
        self.last_update_at = now
        self._derive(changed)
        return changed

    def apply_idu_feature_update(self, frame: List[int], now: Optional[float] = None) -> Dict[str, Any]:
        """Decode the IDU OP90 feature frame observed from the wired controller.

        Controlled 2026-09-18 differential tests identify frame[9] as Night Mode
        (0x4B when ON) and frame[10] as Quiet Mode (0x07 when ON).  OP90 is
        event-driven, so these values remain unknown after process restart until
        an OP90 frame is observed; they are never inferred from a command intent.
        """
        now = time.monotonic() if now is None else now
        if len(frame) != 15 or frame[7] != 0x90:
            raise ValueError("Not an IDU OP90 feature frame")
        changed: Dict[str, Any] = {}
        night_raw = int(frame[9])
        quiet_raw = int(frame[10])
        self._set("night_mode_raw", night_raw, changed)
        self._set("quiet_mode_raw", quiet_raw, changed)
        self._set("night_mode_enabled", bool(night_raw), changed)
        self._set("quiet_mode_enabled", bool(quiet_raw), changed)
        self.last_feature_update_at = now
        return changed

    def _set(self, key: str, value: Any, changed: Dict[str, Any]) -> None:
        if self.values.get(key) != value:
            self.values[key] = value
            changed[key] = value

    def _derive(self, changed: Dict[str, Any]) -> None:
        mode_raw = int(self.values.get("mode_raw", 0))
        mode = "UNKNOWN"
        for name, bit in (("HEAT", 0x40), ("COOL", 0x08), ("AUTO", 0x04)):
            if mode_raw & bit:
                mode = name
                break
        derived = {
            "mode": mode,
            "cycle1_enabled": bool(mode_raw & 0x01),
            "cycle2_enabled": bool(mode_raw & 0x02),
            "dhw_enabled": bool(int(self.values.get("dhw_status_raw", 0)) & 0x80),
            "pump_running": bool(int(self.values.get("pump_status_raw", 0)) & 0x80),
            # Verified on the current installation and documented by Alessio:
            # parameter 0 = WRITE_LOCK1 (0/31), parameter 9 = WRITE_LOCK2 (0/255).
            "controller_locked": bool(int(self.values.get("write_lock1", 0)) or int(self.values.get("write_lock2", 0))),
            # Current capture: PARAM 8 toggled 0->1 at DHW setpoint and back to
            # 0 shortly after the production phase stopped. Keep it explicitly
            # provisional until the same behavior is observed for other services.
            "dhw_target_reached_candidate": bool(int(self.values.get("param_8", 0))),
            # Alessio documents bit 4 of CYCLE MODE as a possible pump-enable
            # flag. It remained set while the DHW pump itself was stopped, so it
            # is configuration/state, not proof of active heating.
            "cycle_mode_pump_enable_candidate": bool(int(self.values.get("cycle_mode_raw", 0)) & 0x10),
            # Hi-Therma APK controlDid16/17 plus the documented CYCLE MODE
            # bit layout establish these two water-cycle ECO flags. They are
            # read-only in v0.5.4; Remote Command preservation is not yet mapped.
            "cycle1_water_eco_enabled": bool(int(self.values.get("cycle_mode_raw", 0)) & 0x01),
            "cycle2_water_eco_enabled": bool(int(self.values.get("cycle_mode_raw", 0)) & 0x02),
            # Controlled 2026-09-18 Favourite/Auto Heat OFF->ON->OFF test:
            # parameter 22 changed 0x80 -> 0x88 -> 0x80, i.e. bit 0x08.
            # A simultaneous AUX status byte changed 0x04 -> 0x06 -> 0x04.
            # This is read-only until the originating controller command is mapped.
            "auto_heat_enabled": bool(int(self.values.get("water_pump_config_raw", 0)) & 0x08),
        }
        room_mask = int(self.values.get("room_enable_raw", 0))
        for cycle in (1, 2):
            for room in range(1, 5):
                if cycle == 1:
                    bit = (room - 1) * 2
                else:
                    bit = (room - 1) * 2 + 1
                derived[f"cycle{cycle}_room{room}_enabled"] = bool(room_mask & (1 << bit))
        for key, value in derived.items():
            self._set(key, value, changed)

    def snapshot(self) -> Dict[str, Any]:
        return dict(self.values)


class ProtocolEngine:
    def __init__(self, config: Dict[str, Any], cli: argparse.Namespace):
        self.cfg = config
        self.cli = cli
        self.log = logging.getLogger("hnet2mqtt")
        self.lock = threading.RLock()
        self.state = HNetState()
        self.client: Optional[mqtt.Client] = None
        self.running = True
        self.state_synchronized = False
        self.connected_at = 0.0
        self.passive_deadline = 0.0
        self.last_probe_at = 0.0
        self.probe_attempts = 0
        self.last_keepalive_at = 0.0
        self.last_periodic_status_at = 0.0
        self.last_aux_poll_at = 0.0
        self.last_aux_status_at = 0.0
        self.pending_request: Optional[Tuple[str, int, float]] = None
        # remote role, controller source, receive timestamp, opcode; used to
        # classify the following SRC,06 ACK as physical or firmware-local.
        self.pending_response_for_remote: Optional[Tuple[str, int, float, int]] = None
        self.tx_echoes: List[Tuple[str, float]] = []
        # A consumed P1P2MQTT echo must not erase knowledge that the identical
        # wire frame originated here.  Keep a longer non-consuming history so a
        # delayed/duplicate local TX can never become state/presence evidence.
        self.tx_origin_history: List[Tuple[str, float, str]] = []
        self.physical_remote_last_seen = 0.0
        self.last_system_controller_event_at = 0.0
        self.firmware_auto_ack_seen_count = 0
        self.firmware_auto_ack_aux_seen_count = 0
        self.aux_status_seen_count = 0
        self.last_firmware_auto_ack_at = 0.0
        self.firmware_auto_ack_conflict_reported = False
        self.aux_poll_safety_reported = False
        self.virtual_remote_active = False
        self.virtual_takeover_allowed_at = 0.0
        self.last_tx_at = 0.0
        self.last_published: Dict[str, str] = {}
        self.tx_echo_suppressed = 0
        self.self_origin_suppressed = 0
        self.self_origin_last_reason = ""
        self.tx_echo_last_latency_ms = 0.0
        self.tx_echo_max_latency_ms = 0.0
        self.tx_echo_slow_count = 0
        self.telemetry: Dict[str, Dict[str, Any]] = {"system": {}, "aux": {}, "idu": {}, "odu": {}, "odu_controller": {}, "derived": {}, "energy": {}}
        self.telemetry_updated_at: Dict[str, Dict[str, float]] = {k: {} for k in self.telemetry}
        self.telemetry_last_seen_at: Dict[str, float] = {k: 0.0 for k in TELEMETRY_FIELDS}
        self.telemetry_freshness_last_publish_at = 0.0
        self.retained_cleanup_done = False
        self.active_service_candidate = "unknown"
        self.active_service_confidence = 0
        # Shadow of the physical Hi-Mit Remote Command CYCLE ENABLE byte.
        # Pool is bit 4 (mask 0x08). This is command intent, not yet a
        # confirmed periodic System Controller pool-state field.
        self.remote_cycle_enable_raw: Optional[int] = None
        self.remote_cycle_enable_seen_at = 0.0

        # Installation profile. Explicit true/false values in config are
        # authoritative. "auto" starts UNKNOWN and is promoted to PRESENT only
        # from positive protocol evidence. Absence is never inferred from silence.
        # The controller clearly stores this installation configuration, but the
        # exact H-NET bitmap/parameter has not yet been identified in our captures.
        icfg = config.get("installation", {})
        service_cfg = icfg.get("services", {}) if isinstance(icfg, dict) else {}
        self.installation_presence: Dict[str, Optional[bool]] = {}
        self.installation_presence_source: Dict[str, str] = {}
        self.installation_presence_confidence: Dict[str, int] = {}
        self.installation_explicit: Dict[str, bool] = {}
        for service in SERVICE_KEYS:
            value = parse_presence(service_cfg.get(service, "auto"))
            self.installation_presence[service] = value
            self.installation_explicit[service] = value is not None
            self.installation_presence_source[service] = "config" if value is not None else "unknown"
            self.installation_presence_confidence[service] = 100 if value is not None else 0
        self.installation_publish_unknown = bool(icfg.get("publish_unknown_entities", True)) if isinstance(icfg, dict) else True
        self.installation_last_doc = ""

        # OP60/OP65 are configuration-profile frames. They are uncommon in normal
        # operation, therefore their latest raw frames are persisted and replayed
        # locally at startup. The cache never injects traffic on H-NET.
        self.controller_configuration: Dict[str, Any] = {}
        self.controller_limits: Dict[str, Any] = {}
        self.controller_profile_frames: Dict[str, str] = {}
        self.controller_configuration_last_doc = ""
        self.controller_limits_last_doc = ""

        # v2 deliberately does not import v1 thermal totals. v1 could integrate
        # sparse IDU samples under an unverified flow interpretation; 0.5.2 keeps
        # thermal integration opt-in until suitable high-cadence temperature data
        # has been established.
        self.energy_state: Dict[str, Any] = {"version": 2, "total_delivered_kwh": 0.0, "total_net_kwh": 0.0, "days": {}}
        self.energy_last_sample_at = 0.0
        self.energy_last_power_kw: Optional[float] = None
        self.energy_last_service = "unknown"
        self.energy_last_persist_at = 0.0

        # v0.5.5 event-driven candidate energy estimator. It is deliberately
        # separate from the older hydraulic delta-T integrator: 0x0A is held
        # piecewise-constant until the next sparse IDU event, while OP94 remains
        # a paired interval electrical estimate. Residual electrical loads are
        # model/config driven and are always published as estimates/candidates.
        self.idu_event_params: Dict[int, int] = {}
        self.odu_event_params: Dict[int, int] = {}
        self.candidate_energy_state: Dict[str, Any] = {"version": 1, "days": {}}
        self.candidate_energy_last_update_at = 0.0
        self.candidate_energy_last_day = ""
        self.candidate_energy_last_persist_at = 0.0
        self.candidate_energy_profile = self._candidate_energy_profile()
        self._load_candidate_energy_state()

        # v0.5.6 native OP64 Output-energy buckets. Controlled 2026-09-21
        # evidence shows a ~30-minute cadence and frame[16] * 0.1 kWh as a
        # quantized interval Output value. Multi-day validation shows the sum of
        # transmitted buckets can differ by a few tenths from the controller
        # daily total because the controller appears to retain finer precision.
        # Persist bucket identity as well as totals so retransmissions and daemon
        # restarts cannot double-count a native bucket.
        self.native_output_state: Dict[str, Any] = {"version": 1, "days": {}}
        self.native_output_last_persist_at = 0.0
        self.native_output_active_day = ""
        self._load_native_output_state()
        persisted_native_days = self.native_output_state.get("days", {})
        if isinstance(persisted_native_days, dict) and persisted_native_days:
            self.native_output_active_day = max(persisted_native_days)

        # Native IDU OP93 -> ODU OP94 occurs at about 300 s cadence, including
        # while the compressor is idle. Capture analysis on 2026-09-12/13 shows
        # that OP94 bytes 15..16 describe the preceding request window rather
        # than an instantaneous value. The engineering scale 1 raw = 1 Wh is
        # still intentionally marked candidate until independently validated.
        self.op93_last_seen_at = 0.0
        self.op93_seen_count = 0
        self.op93_pending: Optional[Dict[str, Any]] = None
        self.op94_last_seen_at = 0.0
        self.op94_seen_count = 0
        self.op94_paired_count = 0
        self.op94_missing_response_count = 0
        self.op94_unpaired_response_count = 0
        self.transaction: Optional[ControlTransaction] = None
        self.transaction_seq = 0
        self.last_transaction: Optional[Dict[str, Any]] = None
        self.pending_control_after_refresh: Optional[Dict[str, Any]] = None

        addresses = config.get("addresses", {})
        fallback = config.get("fallback_addresses", {})
        configured = {
            "remote_system": parse_addr(addresses.get("remote_system")),
            "system_controller": parse_addr(addresses.get("system_controller")),
            "remote_aux": parse_addr(addresses.get("remote_aux")),
            "aux_controller": parse_addr(addresses.get("aux_controller")),
            "remote_discovery": parse_addr(addresses.get("remote_discovery")),
            "remote_odu": parse_addr(addresses.get("remote_odu")),
            "odu_controller": parse_addr(addresses.get("odu_controller")),
            "idu_unit": parse_addr(addresses.get("idu_unit")),
            "odu_unit": parse_addr(addresses.get("odu_unit")),
        }
        if cli.remote_system_src is not None:
            configured["remote_system"] = parse_addr(cli.remote_system_src, allow_auto=False)
        if cli.system_controller_src is not None:
            configured["system_controller"] = parse_addr(cli.system_controller_src, allow_auto=False)

        fallbacks = {
            "remote_system": parse_addr(fallback.get("remote_system", 0x29)),
            "system_controller": parse_addr(fallback.get("system_controller")),
            "remote_aux": parse_addr(fallback.get("remote_aux", 0x2F)),
            "aux_controller": parse_addr(fallback.get("aux_controller")),
            "remote_discovery": parse_addr(fallback.get("remote_discovery", 0x39)),
            "remote_odu": parse_addr(fallback.get("remote_odu", 0x3F)),
            "odu_controller": parse_addr(fallback.get("odu_controller")),
            "idu_unit": parse_addr(fallback.get("idu_unit", 0x32)),
            "odu_unit": parse_addr(fallback.get("odu_unit", 0x23)),
        }
        self.addresses = AddressBook(configured, fallbacks)
        self.capture = CaptureRecorder(
            config.get("capture", {}),
            str(config.get("_config_dir", ".")),
            self.log,
        )
        self.capture_last_status_at = 0.0
        self._load_controller_profile_cache()
        self._load_energy_state()

    @property
    def mqtt_cfg(self) -> Dict[str, Any]:
        return self.cfg["mqtt"]

    @property
    def prefix(self) -> str:
        return str(self.mqtt_cfg.get("publish_prefix", "hisense_hnet")).rstrip("/")

    def setup_mqtt(self) -> mqtt.Client:
        client_id = self.mqtt_cfg.get("client_id", "hnet2mqtt")
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        except AttributeError:
            client = mqtt.Client(client_id=client_id)
        if self.mqtt_cfg.get("username"):
            client.username_pw_set(self.mqtt_cfg.get("username"), self.mqtt_cfg.get("password", ""))
        availability = f"{self.prefix}/availability"
        client.will_set(availability, "offline", qos=1, retain=True)
        client.on_connect = self.on_connect
        client.on_message = self.on_message
        client.on_disconnect = self.on_disconnect
        self.client = client
        return client

    def on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        if reason_code != 0:
            self.log.error("MQTT connection failed rc=%s", reason_code)
            return
        now = time.monotonic()
        self.connected_at = now
        passive_seconds = float(self.cfg.get("learning", {}).get("passive_seconds", 65))
        if self.cli.passive_seconds is not None:
            passive_seconds = self.cli.passive_seconds
        self.passive_deadline = now + max(0.0, passive_seconds)
        absence_confirm_seconds = float(self.cfg.get("virtual_remote", {}).get("absence_confirm_seconds", 65))
        self.virtual_takeover_allowed_at = now + max(absence_confirm_seconds, passive_seconds)
        client.subscribe(self.mqtt_cfg["input_topic"], qos=int(self.mqtt_cfg.get("qos", 0)))
        client.subscribe(f"{self.prefix}/cmd/#", qos=1)
        client.subscribe("homeassistant/status", qos=0)
        # Keep HA entities unavailable until a fresh full OP61 status replaces
        # any retained values left by a previous run.
        self.state_synchronized = False
        self.publish(f"{self.prefix}/availability", "syncing", retain=True, force=True)
        if not self.retained_cleanup_done and bool(self.mqtt_cfg.get("clear_volatile_retained_on_connect", True)):
            self._clear_volatile_retained()
            self.retained_cleanup_done = True
        # Durable thermal counters are restored only when the optional local
        # thermal integrator is enabled. OP94 electrical candidates are session
        # observations and start unavailable until a paired native sample arrives.
        if self._thermal_metering_enabled():
            self._publish_energy_values(None, None, None, valid=False)
        self._publish_op94_candidate(None, None, valid=False, force=True)
        self._publish_native_output(force=True)
        self._publish_telemetry_freshness(now, force=True)
        self._publish_op94_freshness(now, force=True)
        if self._thermal_metering_enabled():
            self._publish_flow_candidate_freshness(now, force=True)
        self.publish_addresses(force=True)
        self.publish_installation(force=True)
        self.publish_controller_configuration(force=True)
        self.publish_controller_limits(force=True)
        self.publish_capture_status(force=True)
        self.publish(
            f"{self.prefix}/diagnostic/firmware_auto_ack_configured",
            "ON" if self._firmware_auto_ack_enabled() else "OFF",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/firmware_auto_ack_aux_configured",
            "ON" if self._firmware_auto_ack_aux_enabled() else "OFF",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/firmware_auto_ack_seen_count",
            str(self.firmware_auto_ack_seen_count),
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/firmware_auto_ack_aux_seen_count",
            str(self.firmware_auto_ack_aux_seen_count),
            force=True,
        )
        self.publish(f"{self.prefix}/diagnostic/aux_poll_active", "OFF", force=True)
        self.publish(
            f"{self.prefix}/diagnostic/aux_status_seen_count",
            str(self.aux_status_seen_count),
            force=True,
        )
        self.firmware_auto_ack_conflict_reported = False
        self.aux_poll_safety_reported = False
        self.publish(f"{self.prefix}/diagnostic/firmware_auto_ack_conflict", "OFF", force=True)
        self.publish(f"{self.prefix}/diagnostic/tx_echo_window_seconds", str(self._tx_echo_timeout_seconds()), force=True)
        self.publish(f"{self.prefix}/diagnostic/self_origin_window_seconds", str(self._self_origin_timeout_seconds()), force=True)
        self.publish(f"{self.prefix}/diagnostic/self_origin_suppressed", "0", force=True)
        self.publish(f"{self.prefix}/diagnostic/self_origin_last_reason", "", force=True)
        self.publish(f"{self.prefix}/diagnostic/tx_echo_latency_ms", "0.0", force=True)
        self.publish(f"{self.prefix}/diagnostic/tx_echo_max_latency_ms", "0.0", force=True)
        self.publish(f"{self.prefix}/diagnostic/tx_echo_slow_count", "0", force=True)
        self.publish_discovery()
        self.capture.write(
            "session_start",
            broker=str(self.cli.broker or self.mqtt_cfg.get("broker", "")),
            input_topic=str(self.mqtt_cfg.get("input_topic", "")),
            publish_prefix=self.prefix,
            dry_run=bool(self.cli.dry_run),
            no_active_probe=bool(self.cli.no_active_probe),
            no_virtual_remote=bool(self.cli.no_virtual_remote),
        )
        self.log.info("Connected. Passive learning for %.1f s", passive_seconds)

    def on_disconnect(self, client: mqtt.Client, userdata: Any, disconnect_flags: Any = None, reason_code: Any = 0, properties: Any = None) -> None:
        self.log.warning("MQTT disconnected rc=%s", reason_code)

    def on_message(self, client: mqtt.Client, userdata: Any, msg: Any) -> None:
        payload = msg.payload.decode("utf-8", errors="replace").strip()
        with self.lock:
            if msg.topic == self.mqtt_cfg["input_topic"]:
                frame = parse_raw_payload(payload)
                if self.capture.include_raw_bus:
                    self.capture.write(
                        "raw_rx",
                        topic=msg.topic,
                        payload=payload,
                        frame_hex=None if frame is None else frame_hex(frame),
                        parsed=frame is not None,
                        valid=None if frame is None else bool(valid_hseries_frame(frame)),
                    )
                if frame is None:
                    return
                self.handle_frame(frame)
                return
            if msg.topic == "homeassistant/status":
                if payload.lower() == "online":
                    self.publish_discovery()
                return
            if msg.topic.startswith(f"{self.prefix}/cmd/"):
                command = msg.topic[len(self.prefix) + 5 :]
                if self.capture.include_commands:
                    self.capture.write("mqtt_command", topic=msg.topic, command=command, payload=payload)
                self.handle_command(command, payload)

    def handle_frame(self, frame: List[int]) -> None:
        now = time.monotonic()
        if len(frame) < 2:
            return
        if len(frame) >= 3 and frame[2] != len(frame):
            self.log.debug("Ignoring frame with LEN mismatch: %s", frame_hex(frame))
            return
        if not valid_hseries_frame(frame):
            self.log.debug("Checksum/ACK validation failed: %s", frame_hex(frame))
            return

        # P1P2MQTT reports our own writes back on the raw RX topic.  Never use
        # those echoes for presence detection, role learning, ACK correlation or
        # transaction confirmation.  This is essential when replacing Hi-Mit.
        own_echo = self._consume_tx_echo(frame, now)
        if own_echo:
            self.tx_echo_suppressed += 1
            self.publish(f"{self.prefix}/diagnostic/tx_echo_suppressed", str(self.tx_echo_suppressed))
            self.publish(f"{self.prefix}/diagnostic/tx_echo_latency_ms", f"{self.tx_echo_last_latency_ms:.1f}")
            self.publish(f"{self.prefix}/diagnostic/tx_echo_max_latency_ms", f"{self.tx_echo_max_latency_ms:.1f}")
            self.publish(f"{self.prefix}/diagnostic/tx_echo_slow_count", str(self.tx_echo_slow_count))
            self.log.debug("Suppressed TX echo: %s", frame_hex(frame))
            return

        # Primary echo matching is one-shot for latency diagnostics.  A second,
        # longer origin ledger is non-consuming: if the same wire frame appears
        # again (or its first echo arrives outside the short echo window), it is
        # still our own TX and is not allowed to become observed machine state,
        # physical-remote presence or command shadow.
        origin_reason = self._recent_self_origin_reason(frame, now)
        if origin_reason is not None:
            self.self_origin_suppressed += 1
            self.self_origin_last_reason = origin_reason
            self.publish(f"{self.prefix}/diagnostic/self_origin_suppressed", str(self.self_origin_suppressed))
            self.publish(f"{self.prefix}/diagnostic/self_origin_last_reason", origin_reason, force=True)
            self.log.debug("Suppressed self-origin frame (%s): %s", origin_reason, frame_hex(frame))
            return

        src = frame[0]

        # Integrate the previous event-driven candidate state up to this bus
        # timestamp before applying any updates carried by the current frame.
        self._integrate_candidate_energy(now)

        # A controller status/update is normally followed immediately by its
        # remote ACK. If another data frame intervenes, discard the old ACK
        # expectation rather than correlating an unrelated ACK later.
        if len(frame) != 2 and self.pending_response_for_remote is not None:
            self.pending_response_for_remote = None

        if len(frame) == 2 and frame[1] == 0x06:
            self._handle_transaction_ack(src, now)
            self._learn_from_ack(src, now)
            return

        # Hi-Mit System remote signatures: keepalive/status request/remote command.
        if self._is_remote_system_frame(frame):
            self.physical_remote_last_seen = now
            self._refresh_firmware_auto_ack_conflict(now, report=True)
            if self.addresses.learn("remote_system", src, "passive_signature", 95, now):
                self.publish_addresses(force=True)
            if self._is_status_request(frame):
                self.pending_request = ("system", src, now)
            elif self._is_remote_command(frame):
                # Byte 16 is CYCLE ENABLE: C1=0x01, C2=0x02, DHW=0x04, POOL=0x08.
                # Keep a shadow so later writes can preserve the POOL bit rather than
                # accidentally clearing it. This is observed command intent only.
                self.remote_cycle_enable_raw = int(frame[16])
                self.remote_cycle_enable_seen_at = now
                self.publish(f"{self.prefix}/diagnostic/remote_cycle_enable_raw", str(self.remote_cycle_enable_raw))
                self.publish(
                    f"{self.prefix}/derived/pool_enabled_commanded_candidate",
                    "ON" if self.remote_cycle_enable_raw & CYCLE_ENABLE_POOL else "OFF",
                )
                for service, bit in (("cycle1", CYCLE_ENABLE_C1), ("cycle2", CYCLE_ENABLE_C2), ("dhw", CYCLE_ENABLE_DHW), ("pool", CYCLE_ENABLE_POOL)):
                    if self.remote_cycle_enable_raw & bit:
                        self._mark_service_present(service, "remote_command_enable_bit", 98)

        # Other documented Hi-Mit roles.
        if self._is_remote_aux_request(frame):
            # A non-local 0x2F request proves that a physical Hi-Mit (or an
            # equivalent external remote) is active. Local polls are consumed
            # above by TX echo suppression and never reach this branch.
            self.physical_remote_last_seen = now
            self._refresh_firmware_auto_ack_conflict(now, report=True)
            if self.addresses.learn("remote_aux", src, "passive_signature", 95, now):
                self.publish_addresses(force=True)
            self.pending_request = ("aux", src, now)
        elif self._is_remote_discovery(frame):
            if self.addresses.learn("remote_discovery", src, "passive_signature", 90, now):
                self.publish_addresses(force=True)
        elif self._is_remote_odu_request(frame):
            if self.addresses.learn("remote_odu", src, "passive_signature", 90, now):
                self.publish_addresses(force=True)
            self.pending_request = ("odu", src, now)

        # IDU -> ODU request. Alessio documents this role at decimal 50 -> 35;
        # the current installation uses 0x19 -> 0x23. Learn by signature, not address.
        if self._is_idu_odu_request(frame):
            if self.addresses.learn("idu_unit", src, "passive_signature", 95, now):
                self.publish_addresses(force=True)
            self.pending_request = ("idu_odu", src, now)

        # Periodic IDU -> ODU OP93 request. The following ODU OP94
        # reply is decoded separately; use the request signature for role
        # learning without pretending that the frame contains a destination.
        if self._is_idu_odu_energy_request(frame):
            if self.addresses.learn("idu_unit", src, "idu_odu_op93_signature", 96, now):
                self.publish_addresses(force=True)
            self._observe_idu_op93(frame, now)
            self.pending_request = ("idu_odu", src, now)

        # IDU OP90 is emitted by the wired controller for Favourite Quiet/Night
        # changes. Controlled tests identify the two bytes; unlike System OP61
        # this is event-driven, so never synthesize a value before seeing OP90.
        if self._is_idu_feature_update(frame):
            if self.addresses.learn("idu_unit", src, "idu_op90_signature", 97, now):
                self.publish_addresses(force=True)
            changed = self.state.apply_idu_feature_update(frame, now)
            self.log.info(
                "IDU OP90 feature update from 0x%02X: night_raw=0x%02X quiet_raw=0x%02X",
                src, int(frame[9]), int(frame[10]),
            )
            self.publish_state(changed, full=False)
            return

        # System Controller full status.
        if self._is_system_status(frame):
            confidence = 100 if self._pending_matches("system", now) else 96
            if self.addresses.learn("system_controller", src, "status_signature", confidence, now):
                self.publish_addresses(force=True)
            before = self.state.snapshot()
            initial_full = self.state.last_status_at <= 0
            changed = self.state.apply_status(frame, now)
            self._log_system_parameter_changes(frame, before, changed, initial_full=initial_full)
            self.last_system_controller_event_at = now
            self.telemetry_last_seen_at["system"] = now
            self.state_synchronized = True
            self.publish(f"{self.prefix}/availability", "online", retain=True, force=True)
            self.log.info("System status synchronized from 0x%02X (%d fields changed)", src, len(changed))
            self.publish_state(changed, full=True)
            self._publish_control_preservation_guard()
            self._observe_installation_from_state()
            self._refresh_derived_operation(now)
            self._transaction_observe_state(changed, src, now)
            self.pending_response_for_remote = ("system", src, now, 0x61)
            self._maybe_ack_controller_frame(src)
            return

        # System Controller incremental updates.
        if self._is_system_update(frame):
            if self.addresses.learn("system_controller", src, "parameter_update_signature", 96, now):
                self.publish_addresses(force=True)
            before = self.state.snapshot()
            changed = self.state.apply_parameter_update(frame, now)
            self._log_system_parameter_changes(frame, before, changed)
            self.last_system_controller_event_at = now
            self.telemetry_last_seen_at["system"] = now
            self.log.info("System update from 0x%02X: %s", src, ", ".join(f"{k}={v}" for k, v in changed.items()) or "no changes")
            self.publish_state(changed, full=False)
            self._publish_control_preservation_guard()
            self._observe_installation_from_state()
            self._refresh_derived_operation(now)
            self._transaction_observe_state(changed, src, now)
            self.pending_response_for_remote = ("system", src, now, 0x63)
            self._maybe_ack_controller_frame(src)
            return

        # System Controller supplemental replies observed after OP61. OP60 is
        # the installation/configuration profile and OP65 carries controller
        # limits. Raw payloads are still preserved alongside semantic decoding.
        if self._is_system_supplemental(frame):
            if self.addresses.learn("system_controller", src, "supplemental_signature", 96, now):
                self.publish_addresses(force=True)
            self.last_system_controller_event_at = now
            self._decode_system_supplemental(frame)
            self.pending_response_for_remote = ("system", src, now, frame[7])
            self._maybe_ack_controller_frame(src)
            return

        # Native Energy Data Output bucket (OP64). This is emitted by the
        # System Controller independently of OP61/OP63 status traffic.
        if self._is_system_output_energy_op64(frame):
            if self.addresses.learn("system_controller", src, "op64_output_energy_signature", 97, now):
                self.publish_addresses(force=True)
            self.last_system_controller_event_at = now
            self._decode_system_output_energy_op64(frame)
            self.pending_response_for_remote = ("system", src, now, 0x64)
            self._maybe_ack_controller_frame(src)
            return

        # Auxiliary controller status (documented address 242, current bus 0x79).
        if self._is_aux_status(frame):
            if self.addresses.learn("aux_controller", src, "aux_status_signature", 96, now):
                self.publish_addresses(force=True)
            self._decode_aux_status(frame)
            self.last_aux_status_at = now
            self.aux_status_seen_count += 1
            self.publish(
                f"{self.prefix}/diagnostic/aux_status_seen_count",
                str(self.aux_status_seen_count),
            )
            self.pending_response_for_remote = ("aux", src, now, 0x6C)

        # Sparse/event-driven IDU and ODU parameter/value updates. These are
        # separate from the slower full telemetry frames and are essential for
        # live water temperatures, compressor frequency and the 0x0A thermal
        # output candidate.
        if self._is_idu_parameter_events(frame):
            if self.addresses.learn("idu_unit", src, "idu_parameter_event_signature", 97, now):
                self.publish_addresses(force=True)
            self._decode_idu_parameter_events(frame, now)

        if self._is_odu_parameter_events(frame):
            if self.addresses.learn("odu_unit", src, "odu_parameter_event_signature", 97, now):
                self.publish_addresses(force=True)
            self._decode_odu_parameter_events(frame, now)

        # IDU and ODU telemetry.  The source addresses are learned by protocol
        # signatures, therefore this also works when they differ from Alessio's bus.
        if self._is_idu_telemetry(frame):
            if self.addresses.learn("idu_unit", src, "idu_telemetry_signature", 96, now):
                self.publish_addresses(force=True)
            self._decode_idu_telemetry(frame)

        if self._is_odu_telemetry(frame):
            if self.addresses.learn("odu_unit", src, "odu_telemetry_signature", 96, now):
                self.publish_addresses(force=True)
            self._decode_odu_telemetry(frame)

        if self._is_odu_op94(frame):
            if self.addresses.learn("odu_unit", src, "odu_op94_signature", 97, now):
                self.publish_addresses(force=True)
            self._decode_odu_op94(frame, now)

        # ODU-controller response to the 0x3F Hi-Mit role (documented address
        # 243 / current bus 0xF3). Keep most fields raw until correlation gives
        # us installation-specific confidence.
        if self._is_odu_controller_status(frame):
            if self.addresses.learn("odu_controller", src, "odu_controller_signature", 96, now):
                self.publish_addresses(force=True)
            self._decode_odu_controller_status(frame)

        # A 48-byte response directly following an auxiliary/ODU request learns its peer.
        if len(frame) == 48 and self.pending_request and now - self.pending_request[2] < 1.5:
            role, remote_src, _ = self.pending_request
            if role == "aux":
                if self.addresses.learn("aux_controller", src, "request_response", 90, now):
                    self.publish_addresses(force=True)
            elif role == "odu":
                if self.addresses.learn("odu_controller", src, "request_response", 90, now):
                    self.publish_addresses(force=True)

    def _learn_from_ack(self, ack_src: int, now: float) -> None:
        if self.pending_request and now - self.pending_request[2] < 1.5:
            role, remote_src, _ = self.pending_request
            if ack_src != remote_src:
                target_role = {
                    "system": "system_controller",
                    "aux": "aux_controller",
                    "odu": "odu_controller",
                    "idu_odu": "odu_unit",
                }.get(role)
                if target_role and self.addresses.learn(target_role, ack_src, "ack_correlation", 100, now):
                    self.publish_addresses(force=True)
                # The immediate ACK already identifies the responding peer. Do
                # not leave the request pending on a busy bus: a later unrelated
                # ACK could otherwise be mis-correlated.
                self.pending_request = None
                return
        # ACK after a System/AUX controller response identifies the matching
        # remote role and lets us distinguish firmware-local ACKs.
        if self.pending_response_for_remote and now - self.pending_response_for_remote[2] < 1.0:
            remote_role, controller_src, _, response_opcode = self.pending_response_for_remote
            if ack_src != controller_src:
                remote_key = "remote_aux" if remote_role == "aux" else "remote_system"
                remote_src = self.addresses.get(remote_key)
                firmware_ack_enabled = (
                    self._firmware_auto_ack_aux_enabled()
                    if remote_role == "aux"
                    else self._firmware_auto_ack_enabled()
                )
                firmware_local = bool(
                    firmware_ack_enabled
                    and remote_src is not None
                    and ack_src == remote_src
                )
                source = "firmware_auto_ack" if firmware_local else "response_ack_correlation"
                if self.addresses.learn(remote_key, ack_src, source, 100, now):
                    self.publish_addresses(force=True)
                if firmware_local:
                    self.firmware_auto_ack_seen_count += 1
                    if remote_role == "aux":
                        self.firmware_auto_ack_aux_seen_count += 1
                    self.last_firmware_auto_ack_at = now
                    if remote_role == "system":
                        self.last_system_controller_event_at = now
                    self.publish(
                        f"{self.prefix}/diagnostic/firmware_auto_ack_seen_count",
                        str(self.firmware_auto_ack_seen_count),
                    )
                    self.publish(
                        f"{self.prefix}/diagnostic/firmware_auto_ack_aux_seen_count",
                        str(self.firmware_auto_ack_aux_seen_count),
                    )
                    self.publish(f"{self.prefix}/diagnostic/firmware_auto_ack", "ON")
                    self.log.debug(
                        "Firmware-local %s ACK observed from 0x%02X after controller OP 0x%02X",
                        remote_role, ack_src, response_opcode,
                    )
                elif not self._is_own_recent_ack(ack_src, now):
                    self.physical_remote_last_seen = now
            self.pending_response_for_remote = None

    def _pending_matches(self, role: str, now: float) -> bool:
        return bool(self.pending_request and self.pending_request[0] == role and now - self.pending_request[2] < 1.5)

    @staticmethod
    def _is_status_request(f: List[int]) -> bool:
        return len(f) == 9 and f[1] == 0x00 and f[3:8] == [0xCA, 0xA0, 0x01, 0x01, 0x61]

    @staticmethod
    def _is_remote_command(f: List[int]) -> bool:
        return len(f) == 48 and f[1] == 0x00 and f[3:9] == [0xCA, 0xA0, 0x01, 0x01, 0x6B, 0x3E]

    @classmethod
    def _is_remote_system_frame(cls, f: List[int]) -> bool:
        keepalive = len(f) == 9 and f[1] == 0x00 and f[3:8] == [0xCA, 0xA0, 0xFF, 0xFF, 0xF1]
        return keepalive or cls._is_status_request(f) or cls._is_remote_command(f)

    @staticmethod
    def _is_remote_aux_request(f: List[int]) -> bool:
        return len(f) == 10 and f[1] == 0x00 and f[3:9] == [0xCA, 0xA0, 0x01, 0x01, 0x6C, 0x00]

    @staticmethod
    def _is_remote_discovery(f: List[int]) -> bool:
        return len(f) == 10 and f[1] == 0x03 and f[3:9] == [0xCA, 0xA0, 0xFF, 0xFF, 0x00, 0x00]

    @staticmethod
    def _is_remote_odu_request(f: List[int]) -> bool:
        return len(f) == 9 and f[1] == 0x01 and f[3:7] == [0xCA, 0xA0, 0x01, 0x00] and f[7] in (0x00, 0x01)

    @staticmethod
    def _is_idu_feature_update(f: List[int]) -> bool:
        # 2026-09-18 controlled controller capture:
        # 19 00 0F 01 01 01 00 90 00 <night> <quiet> 00 00 00 CRC.
        return len(f) == 15 and f[1] == 0x00 and f[3:8] == [0x01, 0x01, 0x01, 0x00, 0x90]

    @staticmethod
    def _is_idu_odu_request(f: List[int]) -> bool:
        # Documented ADDRESS 50 request: 50 00 09 01 01 01 00 F0 CRC.
        return len(f) == 9 and f[1] == 0x00 and f[3:8] == [0x01, 0x01, 0x01, 0x00, 0xF0]

    @staticmethod
    def _is_idu_odu_energy_request(f: List[int]) -> bool:
        # Observed periodically on the current installation:
        #   SRC 00 0D 01 01 01 00 93 .... CRC
        # The bus framing carries a source address; the ODU peer is learned by
        # ACK/response correlation rather than by a destination byte.
        return len(f) == 13 and f[1] == 0x00 and f[3:8] == [0x01, 0x01, 0x01, 0x00, 0x93]

    @staticmethod
    def _is_system_status(f: List[int]) -> bool:
        return len(f) == 48 and f[1] == 0x00 and f[3:9] == [0x01, 0x01, 0x01, 0x00, 0x61, 0x3E]

    @staticmethod
    def _is_system_update(f: List[int]) -> bool:
        return len(f) >= 12 and f[1] == 0x00 and f[3:9] == [0x01, 0x01, 0x01, 0x00, 0x63, 0x3E]

    @staticmethod
    def _is_system_supplemental(f: List[int]) -> bool:
        # OP60 (43 bytes) and OP65 (41 bytes) are System Controller profile
        # frames. Keep the header match permissive enough for other DSW address
        # values while requiring the known opcodes and structural lengths.
        if len(f) not in (41, 43) or f[1] != 0x00 or f[6] != 0x00:
            return False
        return (f[7] == 0x60 and len(f) == 43 and f[8] == 0x3E) or (f[7] == 0x65 and len(f) == 41)

    @staticmethod
    def _is_system_output_energy_op64(f: List[int]) -> bool:
        # Native Energy Data Output bucket observed on the System Controller:
        #   SRC 00 22 01 01 01 00 64 <packed datetime> ... <raw@16> ... CRC
        # 34-byte frames recur at about 30-minute cadence. Controlled 2026-09-21
        # validation established frame[16] * 0.1 kWh as the quantized Output-energy bucket.
        return len(f) == 34 and f[1] == 0x00 and f[3:8] == [0x01, 0x01, 0x01, 0x00, 0x64]

    @staticmethod
    def _is_aux_status(f: List[int]) -> bool:
        return len(f) == 48 and f[1] == 0x00 and f[3:9] == [0x01, 0x01, 0x01, 0x01, 0x6C, 0x3E]

    @staticmethod
    def _is_idu_parameter_events(f: List[int]) -> bool:
        # Sparse/event-driven IDU updates observed on 0x19. Payload is a plain
        # sequence of (parameter_id,value) byte pairs, e.g. 05=gas, 07=liquid,
        # 06=DHW tank, 08=PHEX outlet, 09=water inlet, 0A=unknown output-related raw.
        if len(f) < 10 or f[1] != 0x00 or f[3:7] != [0x01, 0x01, 0x01, 0x00]:
            return False
        payload_len = len(f[7:-1])
        return payload_len >= 2 and payload_len % 2 == 0

    @staticmethod
    def _is_odu_parameter_events(f: List[int]) -> bool:
        # Sparse ODU parameter/value events observed as short 0x23 frames.
        # 0x11 tracks compressor frequency. 0x0F remains raw: the former F2/IDU-liquid label was disproved cross-installation.
        if len(f) != 10 or f[1] != 0x00 or f[3:6] != [0x01, 0x00, 0x01] or f[6] not in (0x01, 0xFF):
            return False
        return True

    @staticmethod
    def _is_idu_telemetry(f: List[int]) -> bool:
        if len(f) not in (28, 32):
            return False
        if f[1] != 0x00 or f[3:7] != [0x01, 0x01, 0x01, 0x00]:
            return False
        return (len(f) == 32 and f[7] == 0x9F) or (len(f) == 28 and f[7] == 0xFF)

    @staticmethod
    def _is_odu_telemetry(f: List[int]) -> bool:
        if f[1] != 0x00:
            return False
        if len(f) == 36:
            return f[3:8] == [0x01, 0x00, 0x01, 0x01, 0xFF]
        if len(f) == 28:
            return f[3:8] == [0x01, 0x00, 0x01, 0xFF, 0xF2]
        return False

    @staticmethod
    def _is_odu_op94(f: List[int]) -> bool:
        # Observed response to the periodic OP93 exchange:
        #   SRC 00 2B 01 00 01 FF 94 ... CRC
        return len(f) == 43 and f[1] == 0x00 and f[3:8] == [0x01, 0x00, 0x01, 0xFF, 0x94]

    @staticmethod
    def _is_odu_controller_status(f: List[int]) -> bool:
        return (
            len(f) == 48
            and f[1] == 0x01
            and f[3:7] == [0x01, 0x00, 0x00, 0xFF]
            and f[7] in (0xC0, 0xC1)
        )

    @staticmethod
    def _clean_sensor(v: int) -> Optional[int]:
        return None if v in (0x81,) else v

    def _publish_telemetry(
        self,
        group: str,
        changed: Dict[str, Any],
        *,
        touch_group_freshness: bool = True,
        force_publish: bool = False,
    ) -> None:
        if not changed:
            return
        now = time.monotonic()
        if touch_group_freshness and group in self.telemetry_last_seen_at:
            self.telemetry_last_seen_at[group] = now
        bucket = self.telemetry.setdefault(group, {})
        newly_valid = any(value is not None and bucket.get(key) is None for key, value in changed.items())
        bucket.update(changed)
        stamps = self.telemetry_updated_at.setdefault(group, {})
        for key, value in changed.items():
            stamps[key] = now
            if value is None:
                # Remove an older retained scalar instead of silently leaving
                # its previous numeric value on the broker.
                self.publish(f"{self.prefix}/telemetry/{group}/{key}", "", retain=True, force=True)
                continue
            self.publish(f"{self.prefix}/telemetry/{group}/{key}", str(value), force=force_publish)
        doc = dict(bucket)
        doc["timestamp"] = time.time()
        self.publish(f"{self.prefix}/telemetry/{group}/json", json.dumps(doc, sort_keys=True), force=True)
        if group in {"aux", "idu"}:
            self._refresh_derived_operation(now)
        if group in {"aux", "idu"}:
            self._update_flow_candidate(now)
        if group == "idu":
            self._update_energy(now)
        if group in {"aux", "odu"}:
            self._publish_candidate_energy(now)
        if newly_valid and self.client:
            # HA discovery is observation-driven. Publish a config
            # exactly when a previously unseen telemetry field gains a value.
            self.publish_discovery()

    def _telemetry_freshness_seconds(self, group: str) -> float:
        defaults = {"system": 3900.0, "aux": 60.0, "idu": 3900.0, "odu": 180.0, "odu_controller": 1800.0}
        configured = self.cfg.get("telemetry", {}).get("freshness_seconds", {})
        return max(1.0, float(configured.get(group, defaults.get(group, 300.0))))

    def _publish_telemetry_freshness(self, now: Optional[float] = None, force: bool = False) -> None:
        now = time.monotonic() if now is None else now
        for group in TELEMETRY_FIELDS:
            seen_at = float(self.telemetry_last_seen_at.get(group, 0.0))
            age = None if seen_at <= 0 else max(0.0, now - seen_at)
            fresh = age is not None and age <= self._telemetry_freshness_seconds(group)
            self.publish(
                f"{self.prefix}/diagnostic/{group}_last_seen_age_seconds",
                "unknown" if age is None else f"{age:.1f}",
                force=force,
            )
            self.publish(
                f"{self.prefix}/diagnostic/{group}_telemetry_fresh",
                "ON" if fresh else "OFF",
                force=force,
            )

    def _publish_op94_freshness(self, now: Optional[float] = None, force: bool = False) -> None:
        now = time.monotonic() if now is None else now
        age = None if self.op94_last_seen_at <= 0 else max(0.0, now - self.op94_last_seen_at)
        max_age = max(1.0, float(self.cfg.get("energy", {}).get("op94_freshness_seconds", 420)))
        fresh = age is not None and age <= max_age
        self.publish(
            f"{self.prefix}/diagnostic/op94_last_seen_age_seconds",
            "" if age is None else f"{age:.1f}",
            force=force,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_fresh",
            "ON" if fresh else "OFF",
            force=force,
        )

    def _volatile_retained_topics(self) -> List[str]:
        topics = [f"{self.prefix}/state/{key}" for key in sorted(STATE_FIELDS)]
        topics.append(f"{self.prefix}/state/json")
        for group, fields in TELEMETRY_FIELDS.items():
            topics.extend(f"{self.prefix}/telemetry/{group}/{key}" for key in sorted(fields))
            topics.append(f"{self.prefix}/telemetry/{group}/json")
        topics.extend(f"{self.prefix}/derived/{key}" for key in sorted(DERIVED_FIELDS))
        topics.append(f"{self.prefix}/derived/json")
        topics.extend(f"{self.prefix}/energy/{key}" for key in sorted(ENERGY_FIELDS))
        topics.extend([
            f"{self.prefix}/diagnostic/last_transaction",
            f"{self.prefix}/diagnostic/remote_cycle_enable_raw",
            f"{self.prefix}/diagnostic/op93_seen_count",
            f"{self.prefix}/diagnostic/op93_interval_seconds",
            f"{self.prefix}/diagnostic/op93_timestamp_raw",
            f"{self.prefix}/diagnostic/op93_controller_datetime",
            f"{self.prefix}/diagnostic/op94_timestamp_raw",
            f"{self.prefix}/diagnostic/op94_controller_datetime",
            f"{self.prefix}/diagnostic/op94_timestamp_matches_op93",
            f"{self.prefix}/diagnostic/op94_interval_seconds",
            f"{self.prefix}/diagnostic/op94_interval_valid",
            f"{self.prefix}/diagnostic/op94_bucket_basis_seconds",
            f"{self.prefix}/diagnostic/op94_bucket_basis_valid",
            f"{self.prefix}/diagnostic/op94_response_latency_ms",
            f"{self.prefix}/diagnostic/op94_paired_count",
            f"{self.prefix}/diagnostic/op94_missing_response_count",
            f"{self.prefix}/diagnostic/op94_unpaired_response_count",
            f"{self.prefix}/diagnostic/op94_last_seen_age_seconds",
            f"{self.prefix}/diagnostic/op94_fresh",
            f"{self.prefix}/diagnostic/op64_timestamp_raw",
            f"{self.prefix}/diagnostic/op64_controller_datetime",
            f"{self.prefix}/diagnostic/op64_payload_hex",
            f"{self.prefix}/diagnostic/flow_candidate_fresh",
            f"{self.prefix}/diagnostic/self_origin_suppressed",
            f"{self.prefix}/diagnostic/self_origin_last_reason",
        ])
        topics.extend(f"{self.prefix}/{suffix}" for suffix in LEGACY_V050_RETAINED_TOPICS)
        return topics

    def _clear_volatile_retained(self) -> None:
        topics = self._volatile_retained_topics()
        for topic in topics:
            self.publish(topic, "", retain=True, force=True)
        self.log.info("Cleared %d volatile retained MQTT topics", len(topics))

    def _decode_system_supplemental(self, f: List[int], source: str = "bus", persist: bool = True) -> None:
        op = int(f[7])
        key = f"op{op:02x}"
        bucket = self.telemetry.setdefault("system", {})
        seen_key = f"{key}_seen_count"
        seen = int(bucket.get(seen_key, 0)) + 1
        # Always preserve the complete data area. Semantic decoding below adds
        # names without discarding evidence useful for later reverse engineering.
        d: Dict[str, Any] = {
            "last_opcode_raw": op,
            "last_frame_length": len(f),
            f"{key}_payload_hex": frame_hex(f[8:-1]),
            seen_key: seen,
        }
        self._publish_telemetry("system", d)
        if source == "cache":
            # Cached OP60/OP65 data is durable configuration evidence, not a
            # current bus observation. Keep its values but leave freshness OFF.
            self.telemetry_last_seen_at["system"] = 0.0

        if op == 0x60:
            self._decode_controller_configuration_op60(f, source=source)
        elif op == 0x65:
            self._decode_controller_limits_op65(f, source=source)

        if persist and op in (0x60, 0x65):
            self.controller_profile_frames[f"op{op:02x}"] = frame_hex(f)
            self._persist_controller_profile_cache()

    def _decode_controller_configuration_op60(self, f: List[int], source: str = "bus") -> None:
        # OP60 layout established by differential captures from Alessio Valeri:
        #   frame[19] bit 0x20 -> DHW configured
        #   frame[19] bit 0x80 -> Pool configured
        #   frame[20] bit 0x80 -> Cycle2 configured (0x40 -> 0xC0 when C2 was added)
        # frame[20] bit 0x40 is a strong C1-presence inference: it is set both in
        # Alessio's C1 installation before C2 was added and in this C1-only system.
        # We use that bit only as positive C1 evidence; a clear bit does not yet
        # prove C1 absence.
        if len(f) != 43 or f[7] != 0x60 or f[8] != 0x3E:
            return
        service_flags = int(f[19])
        cycle_flags = int(f[20])
        c1_candidate = bool(cycle_flags & 0x40)
        c2_present = bool(cycle_flags & 0x80)
        dhw_present = bool(service_flags & 0x20)
        pool_present = bool(service_flags & 0x80)
        doc: Dict[str, Any] = {
            "decode": "op60_topology_v1",
            "source": source,
            "frame_hex": frame_hex(f),
            "payload_hex": frame_hex(f[8:-1]),
            "observed_at": time.time(),
            "service_flags_raw": service_flags,
            "cycle_flags_raw": cycle_flags,
            "unknown_service_bits_raw": service_flags & ~(0x20 | 0x80),
            "unknown_cycle_bits_raw": cycle_flags & ~(0x40 | 0x80),
            "services": {
                "cycle1": {"present_candidate": c1_candidate, "mask": 0x40, "confidence": 95, "basis": "cross_installation_inference"},
                "cycle2": {"present": c2_present, "mask": 0x80, "confidence": 99, "basis": "same_installation_differential"},
                "dhw": {"present": dhw_present, "mask": 0x20, "confidence": 99, "basis": "same_installation_differential"},
                "pool": {"present": pool_present, "mask": 0x80, "confidence": 99, "basis": "same_installation_differential"},
            },
            "raw_fields_09_23": {str(i): int(f[i]) for i in range(9, 24)},
        }
        self.controller_configuration = doc

        # Strong differential evidence allows both PRESENT and ABSENT for these
        # three services. C1 remains positive-only until a differential C1 test.
        self._set_service_presence_from_controller("cycle2", c2_present, "op60:cycle_flags_0x80", 99)
        self._set_service_presence_from_controller("dhw", dhw_present, "op60:service_flags_0x20", 99)
        self._set_service_presence_from_controller("pool", pool_present, "op60:service_flags_0x80", 99)
        if c1_candidate:
            self._mark_service_present("cycle1", "op60:cycle_flags_0x40_candidate", 95)
        self.publish_controller_configuration(force=True)
        self.publish_installation(force=True)
        if self.client:
            self.publish_discovery()

    @staticmethod
    def _limit_pair(lo: int, hi: int, confidence: int, basis: str, candidate: bool = False) -> Dict[str, Any]:
        return {
            "min": int(lo), "max": int(hi), "confidence": int(confidence),
            "basis": basis, "candidate": bool(candidate), "valid_range": bool(lo <= hi),
        }

    def _decode_controller_limits_op65(self, f: List[int], source: str = "bus") -> None:
        if len(f) != 41 or f[7] != 0x65:
            return
        data = list(f[8:-1])
        if len(data) != 32:
            return
        room_pairs = [[int(data[i]), int(data[i + 1])] for i in range(0, 16, 2)]
        doc: Dict[str, Any] = {
            "decode": "op65_limits_v1",
            "source": source,
            "frame_hex": frame_hex(f),
            "payload_hex": frame_hex(data),
            "observed_at": time.time(),
            "room_setpoint_pairs_raw": room_pairs,
            # Alessio's public table explicitly labels the HEAT pairs. Adjacent
            # COOL/DHW/Pool pairs fit the documented parameter order and observed
            # values but remain candidates until a differential test confirms them.
            "cycle1": {
                "cool_candidate": self._limit_pair(data[16], data[17], 80, "adjacent_layout_inference", True),
                "heat": self._limit_pair(data[18], data[19], 96, "documented_alessio", False),
            },
            "cycle2": {
                "cool_candidate": self._limit_pair(data[20], data[21], 80, "adjacent_layout_inference", True),
                "heat": self._limit_pair(data[22], data[23], 96, "documented_alessio", False),
            },
            "dhw_candidate": self._limit_pair(data[24], data[25], 80, "adjacent_layout_inference", True),
            "pool_candidate": self._limit_pair(data[26], data[27], 80, "adjacent_layout_inference", True),
            "tail_raw": [int(v) for v in data[28:32]],
        }
        self.controller_limits = doc
        self.publish_controller_limits(force=True)
        # OP65 may arrive after OP61; republish discovery so HEAT-mode C1/C2
        # controls can immediately use the documented controller limits.
        if self.client:
            self.publish_discovery()

    def _decode_aux_status(self, f: List[int]) -> None:
        # Layout follows Alessio's ADDRESS 242 table.  Names containing
        # 'candidate' or 'raw' remain explicitly provisional.
        d: Dict[str, Any] = {
            "water_temperature": self._clean_sensor(f[10]),
            "tow2_temperature_candidate": self._clean_sensor(f[11]),
            "tow3_temperature_candidate": self._clean_sensor(f[12]),
            "water_setpoint_heat": f[29],
            "field30_raw": f[30],
            "field31_raw": f[31],
            "water_setpoint_cool": f[32],
            "field33_raw": f[33],
            "field34_raw": f[34],
            "dhw_temperature": self._clean_sensor(f[35]),
            "field36_raw": f[36],
            "field37_raw": f[37],
            # Alessio's decoded AUX layout identifies f[38] as WATER PUMP
            # SPEED and f[40] as WATER FLOW. Controlled 2026-09-18 comparison
            # with the wired controller proved f[40] is NOT literal L/min:
            # raw 14 covered displayed ~1.391..1.410 m3/h. Keep the wire value
            # canonical and expose raw*0.1 m3/h only as a coarse approximate/quantized value.
            # f[38] is the EC WP1 PWM input/command: ~5 means max-speed end,
            # 100 means standby; it is not literal pump-speed percent.
            "wp1_pwm_command_percent": f[38],
            "field39_raw": f[39],
            "water_flow_raw": f[40],
            "water_flow_m3h_approx": round(float(f[40]) * float(self.cfg.get("energy", {}).get("aux_flow_scale_m3h_per_raw", 0.1)), 3),
            "unknown1": f[41],
            "unknown2": f[42],
            "unknown3": f[43],
            "field44_raw": f[44],
            "field45_raw": f[45],
            "field46_raw": f[46],
        }
        for i, name in enumerate([
            "cycle1_room1_temperature", "cycle1_room2_temperature",
            "cycle1_room3_temperature", "cycle1_room4_temperature",
            "cycle2_room1_temperature", "cycle2_room2_temperature",
            "cycle2_room3_temperature", "cycle2_room4_temperature",
        ], start=13):
            d[name] = self._clean_sensor(f[i])
        for i, name in enumerate([
            "cycle1_room1_setpoint", "cycle1_room2_setpoint",
            "cycle1_room3_setpoint", "cycle1_room4_setpoint",
            "cycle2_room1_setpoint", "cycle2_room2_setpoint",
            "cycle2_room3_setpoint", "cycle2_room4_setpoint",
        ], start=21):
            d[name] = f[i]
        self._publish_telemetry("aux", d)

    @staticmethod
    def _parameter_pairs(f: List[int], start: int = 7) -> List[Tuple[int, int]]:
        payload = f[start:-1]
        if len(payload) % 2:
            return []
        return [(int(payload[i]), int(payload[i + 1])) for i in range(0, len(payload), 2)]

    def _decode_idu_parameter_events(self, f: List[int], now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        d: Dict[str, Any] = {}
        for param_id, value in self._parameter_pairs(f):
            self.idu_event_params[param_id] = value
            d[f"event_param_{param_id:02X}_raw"] = value
            if param_id == 0x03:
                # Cross-installation evidence: active/operational water target
                # sent by the IDU to the ODU (not necessarily the stored user setpoint).
                d["active_water_target"] = self._clean_sensor(value)
            elif param_id == 0x05:
                d["gas_temperature"] = self._clean_sensor(value)
                # Compatibility: promote the event stream to the live primary.
                d["gas_temperature_candidate"] = self._clean_sensor(value)
            elif param_id == 0x06:
                d["dhw_temperature"] = self._clean_sensor(value)
            elif param_id == 0x07:
                d["liquid_temperature"] = self._clean_sensor(value)
                d["liquid_temperature_candidate"] = self._clean_sensor(value)
            elif param_id == 0x08:
                d["phex_out_temperature"] = self._clean_sensor(value)
                d["phex_out_temperature_candidate"] = self._clean_sensor(value)
            elif param_id == 0x09:
                d["water_inlet_temperature"] = self._clean_sensor(value)
                d["water_inlet_temperature_candidate"] = self._clean_sensor(value)
            elif param_id == 0x0A:
                # Retain the wire value only. The former universal 0.05 kW/raw
                # instantaneous-power interpretation is withdrawn in v0.5.7.
                d["thermal_output_0a_raw"] = value
        self._publish_telemetry("idu", d)
        self._publish_candidate_energy(now)

    def _decode_odu_parameter_events(self, f: List[int], now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        d: Dict[str, Any] = {}
        for param_id, value in self._parameter_pairs(f):
            self.odu_event_params[param_id] = value
            d[f"event_param_{param_id:02X}_raw"] = value
            if param_id == 0x0F:
                d["odu_event_param_0F_raw"] = value
            elif param_id == 0x11:
                d["odu_event_compressor_frequency_hz"] = value
                # The event matches F2 frequency to within ~1 Hz in the long
                # capture and has much higher cadence, so use it as live value.
                d["compressor_frequency_hz"] = value
        self._publish_telemetry("odu", d)
        self._publish_candidate_energy(now)

    def _decode_idu_telemetry(self, f: List[int]) -> None:
        if len(f) == 32:
            d = {
                "message_type_raw": f[7],
                "water_out_temperature_candidate": self._clean_sensor(f[8]),
                "water_setpoint_heat": f[11],
                "field12_raw": f[12],
                "field13_raw": f[13],
                "water_setpoint_cool": f[14],
                "field15_raw": f[15],
                "ambient_temperature_candidate": self._clean_sensor(f[16]),
                "field17_raw": f[17],
                "requested_pump_pwm_raw": f[18],
                "field19_raw": f[19],
                "water_flow_raw": f[20],
                "water_flow_m3h_approx": round(float(f[20]) * float(self.cfg.get("energy", {}).get("aux_flow_scale_m3h_per_raw", 0.1)), 3),
                "cycle_state_raw": f[28],
                "field29_raw": f[29],
                "field30_raw": f[30],
            }
        else:
            d = {
                "message_type_raw": f[8],
                "idu_mode_raw": f[9],
                "idu_configuration_raw": f[10],
                "water_setpoint": f[11],
                "active_water_target": self._clean_sensor(f[11]),
                "field12_raw": f[12],
                "gas_temperature": self._clean_sensor(f[13]),
                "gas_temperature_candidate": self._clean_sensor(f[13]),
                "dhw_temperature": self._clean_sensor(f[14]),
                "field14_raw": f[14],
                "liquid_temperature": self._clean_sensor(f[15]),
                "liquid_temperature_candidate": self._clean_sensor(f[15]),
                "phex_out_temperature": self._clean_sensor(f[16]),
                "phex_out_temperature_candidate": self._clean_sensor(f[16]),
                "water_inlet_temperature": self._clean_sensor(f[17]),
                "water_inlet_temperature_candidate": self._clean_sensor(f[17]),
            }
            for i in range(18, 27):
                d[f"field{i}_raw"] = f[i]
        self._publish_telemetry("idu", d)
        if "idu_configuration_raw" in d:
            self.publish_installation()

    def _decode_odu_telemetry(self, f: List[int]) -> None:
        """Decode ODU F2 telemetry using Alessio Valeri's published layout.

        The 28-byte and 36-byte F2 forms contain the same known ODU values at
        offsets shifted by eight bytes. These mappings are treated as verified
        for the AHZ-044/080 Hi-Therma platform. Cross-installation synchronized
        captures disproved the former IDU-liquid interpretation of f[15]/f[23],
        so that byte is retained only through the generic raw field.
        """
        if len(f) == 36:
            d: Dict[str, Any] = {
                "message_type_raw": f[7],
                "subtype_raw": f[8],
                "outdoor_temperature": self._clean_sensor(f[17]),
                "evap_gas_temperature": self._clean_sensor(f[19]),
                "discharge_temperature": self._clean_sensor(f[21]),
                "field23_raw": f[23],
                "compressor_frequency_hz": f[25],
                "compressor_current_a": f[26],
                "evo_percent": f[27],
            }
            for i in range(28, 35):
                d[f"field{i}_raw"] = f[i]
        else:
            d = {
                "message_type_raw": f[7],
                "subtype_raw": f[8],
                "outdoor_temperature": self._clean_sensor(f[9]),
                "evap_gas_temperature": self._clean_sensor(f[11]),
                "discharge_temperature": self._clean_sensor(f[13]),
                "field15_raw": f[15],
                "compressor_frequency_hz": f[17],
                "compressor_current_a": f[18],
                "evo_percent": f[19],
            }
            for i in range(20, 27):
                d[f"field{i}_raw"] = f[i]
        self._publish_telemetry("odu", d)

    def _op94_nominal_interval(self) -> Tuple[float, float]:
        ecfg = self.cfg.get("energy", {})
        nominal = max(1.0, float(ecfg.get("op94_nominal_interval_seconds", 300)))
        tolerance = max(0.0, float(ecfg.get("op94_interval_tolerance_seconds", 90)))
        return nominal, tolerance

    def _op94_response_timeout(self) -> float:
        return max(0.1, float(self.cfg.get("energy", {}).get("op94_response_timeout_seconds", 2.0)))

    @staticmethod
    def _decode_controller_datetime(raw: Iterable[int]) -> Optional[str]:
        """Decode the four-byte packed controller clock used by OP93/OP94.

        Multi-day 2026-09-12..18 captures establish the layout by differential
        progression across minutes, midnight and dates:
          year  = 2000 + (b0 & 0x7F)
          month = ((b0 >> 7) << 3) | (b1 & 0x07)
          day   = (b1 >> 3) & 0x1F
          hour  = b2 & 0x1F
          min   = b3 & 0x3F
        High flag bits in b2/b3 remain deliberately uninterpreted.  No timezone
        is attached: the controller clock observed in summer is about one hour
        behind Europe/Rome wall time, so this is controller-local time only.
        """
        b = [int(x) & 0xFF for x in raw]
        if len(b) != 4:
            return None
        year = 2000 + (b[0] & 0x7F)
        month = ((b[0] >> 7) << 3) | (b[1] & 0x07)
        day = (b[1] >> 3) & 0x1F
        hour = b[2] & 0x1F
        minute = b[3] & 0x3F
        try:
            return datetime(year, month, day, hour, minute).strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            return None

    def _observe_idu_op93(self, f: List[int], now: Optional[float] = None) -> None:
        """Track the native OP93 request which defines the following OP94 bucket.

        A later OP93 superseding an unanswered request proves the earlier OP94
        response was missed. The request's own interval is the safe time basis
        for a paired OP94 candidate power calculation; OP94-to-OP94 gaps are not.
        """
        now = time.monotonic() if now is None else now
        self._expire_op93_pending(now)
        interval_seconds: Optional[float] = None
        if self.op93_last_seen_at > 0:
            interval_seconds = max(0.0, now - self.op93_last_seen_at)
        self.op93_last_seen_at = now
        self.op93_seen_count += 1
        timestamp_raw = frame_hex(f[8:12]) if len(f) >= 13 else ""
        controller_datetime = self._decode_controller_datetime(f[8:12]) if len(f) >= 13 else None
        self.op93_pending = {
            "seen_at": now,
            "interval_seconds": interval_seconds,
            "sequence": self.op93_seen_count,
            "timestamp_raw": timestamp_raw,
            "controller_datetime": controller_datetime,
        }
        self.publish(f"{self.prefix}/diagnostic/op93_seen_count", str(self.op93_seen_count), force=True)
        self.publish(
            f"{self.prefix}/diagnostic/op93_interval_seconds",
            "" if interval_seconds is None else f"{interval_seconds:.3f}",
            force=True,
        )
        self.publish(f"{self.prefix}/diagnostic/op93_timestamp_raw", timestamp_raw, force=True)
        self.publish(
            f"{self.prefix}/diagnostic/op93_controller_datetime",
            "" if controller_datetime is None else controller_datetime,
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_missing_response_count",
            str(self.op94_missing_response_count),
            force=True,
        )

    def _expire_op93_pending(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        pending = self.op93_pending
        if not pending:
            return
        if now - float(pending.get("seen_at", now)) <= self._op94_response_timeout():
            return
        self.op94_missing_response_count += 1
        self.op93_pending = None
        self.publish(
            f"{self.prefix}/diagnostic/op94_missing_response_count",
            str(self.op94_missing_response_count),
            force=True,
        )

    def _publish_op94_candidate(
        self,
        energy_wh: Optional[float],
        power_w: Optional[float],
        *,
        valid: bool,
        bucket_datetime: Optional[str] = None,
        force: bool = False,
    ) -> None:
        values = {
            "electrical_energy_interval_candidate_wh": energy_wh,
            "electrical_power_avg_candidate_w": power_w,
            "electrical_bucket_datetime": bucket_datetime,
            "op94_candidate_valid": bool(valid),
        }
        bucket = self.telemetry.setdefault("energy", {})
        bucket.update(values)
        for key, value in values.items():
            topic = f"{self.prefix}/energy/{key}"
            if isinstance(value, bool):
                self.publish(topic, "ON" if value else "OFF", force=force)
            elif value is None:
                self.publish(topic, "", retain=True, force=True)
            elif isinstance(value, (int, float)):
                text = f"{float(value):.3f}".rstrip("0").rstrip(".")
                self.publish(topic, text, force=force)
            else:
                self.publish(topic, str(value), force=force)

    def _decode_odu_op94(self, f: List[int], now: Optional[float] = None) -> None:
        """Decode OP94 raw value and conservative candidate interval semantics.

        2026-09-12/13 capture analysis (hundreds of native exchanges) shows the
        value follows the *preceding* ~5-minute OP93 window: correlation with
        preceding 5-minute mean compressor current is ~0.995, and start/stop
        transients lag exactly as an interval quantity should. It is therefore
        not treated as instantaneous. Independent whole-unit metering strongly
        supports 1 raw ~= 1 Wh, but that engineering scale remains candidate.
        """
        now = time.monotonic() if now is None else now
        raw = (int(f[15]) << 8) | int(f[16])
        self.op94_seen_count += 1

        observed_interval_seconds: Optional[float] = None
        if self.op94_last_seen_at > 0:
            observed_interval_seconds = max(0.0, now - self.op94_last_seen_at)
        self.op94_last_seen_at = now

        op94_timestamp_raw = frame_hex(f[8:12]) if len(f) >= 13 else ""
        op94_controller_datetime = self._decode_controller_datetime(f[8:12]) if len(f) >= 13 else None
        pending = self.op93_pending
        paired = False
        response_latency_ms: Optional[float] = None
        basis_seconds: Optional[float] = None
        paired_timestamp_raw = ""
        if pending:
            latency = max(0.0, now - float(pending.get("seen_at", now)))
            if latency <= self._op94_response_timeout():
                paired = True
                response_latency_ms = latency * 1000.0
                basis_seconds = pending.get("interval_seconds")
                paired_timestamp_raw = str(pending.get("timestamp_raw", ""))
                self.op94_paired_count += 1
                self.op93_pending = None
        if not paired:
            self.op94_unpaired_response_count += 1

        nominal, tolerance = self._op94_nominal_interval()
        observed_interval_valid = bool(
            observed_interval_seconds is not None
            and abs(observed_interval_seconds - nominal) <= tolerance
        )
        basis_valid = bool(
            paired
            and basis_seconds is not None
            and abs(float(basis_seconds) - nominal) <= tolerance
        )

        # Every native bucket is published, even if raw is unchanged or zero.
        # op94_seen_count also provides an explicit monotonically increasing
        # event sequence for consumers that deduplicate identical MQTT payloads.
        self._publish_telemetry("odu", {
            "op94_value_raw": raw,
            "op94_payload_hex": frame_hex(f[8:-1]),
            "op94_seen_count": self.op94_seen_count,
        }, touch_group_freshness=False, force_publish=True)

        timestamp_matches_op93 = bool(paired and paired_timestamp_raw and paired_timestamp_raw == op94_timestamp_raw)
        self.publish(f"{self.prefix}/diagnostic/op94_timestamp_raw", op94_timestamp_raw, force=True)
        self.publish(
            f"{self.prefix}/diagnostic/op94_controller_datetime",
            "" if op94_controller_datetime is None else op94_controller_datetime,
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_timestamp_matches_op93",
            "ON" if timestamp_matches_op93 else "OFF",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_interval_seconds",
            "" if observed_interval_seconds is None else f"{observed_interval_seconds:.3f}",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_interval_valid",
            "ON" if observed_interval_valid else "OFF",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_bucket_basis_seconds",
            "" if basis_seconds is None else f"{float(basis_seconds):.3f}",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_bucket_basis_valid",
            "ON" if basis_valid else "OFF",
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_response_latency_ms",
            "" if response_latency_ms is None else f"{response_latency_ms:.1f}",
            force=True,
        )
        self.publish(f"{self.prefix}/diagnostic/op94_paired_count", str(self.op94_paired_count), force=True)
        self.publish(
            f"{self.prefix}/diagnostic/op94_missing_response_count",
            str(self.op94_missing_response_count),
            force=True,
        )
        self.publish(
            f"{self.prefix}/diagnostic/op94_unpaired_response_count",
            str(self.op94_unpaired_response_count),
            force=True,
        )

        candidate_energy_wh: Optional[float] = float(raw) if paired else None
        candidate_power_w: Optional[float] = None
        if basis_valid and float(basis_seconds) > 0:
            candidate_power_w = float(raw) * 3600.0 / float(basis_seconds)
        self._publish_op94_candidate(
            candidate_energy_wh,
            candidate_power_w,
            valid=paired,
            bucket_datetime=op94_controller_datetime,
            force=True,
        )
        if candidate_energy_wh is not None:
            self._add_op94_candidate_energy(candidate_energy_wh, op94_controller_datetime)
            self._publish_candidate_energy(now, force=True)
        self._publish_op94_freshness(now, force=True)

    def _decode_odu_controller_status(self, f: List[int]) -> None:
        # Alessio's public C0/C1 tables contain several useful labels, but also
        # repeated positions, question-marked fields and still-unknown bytes. Keep
        # the complete payload by position until each published label can be given
        # an unambiguous stable semantic name; do not invent electrical power here.
        d: Dict[str, Any] = {"op_raw": f[7]}
        for i in range(8, 47):
            d[f"field{i:02d}_raw"] = f[i]
        self._publish_telemetry("odu_controller", d)

    def _local_day(self) -> str:
        tz_name = str(self.cfg.get("energy", {}).get("timezone", "Europe/Rome"))
        try:
            tz = ZoneInfo(tz_name)
            return datetime.now(tz).date().isoformat()
        except Exception:
            return datetime.now().astimezone().date().isoformat()

    def _native_output_state_path(self) -> Path:
        ecfg = self.cfg.get("energy", {}) if isinstance(self.cfg.get("energy", {}), dict) else {}
        ncfg = ecfg.get("native_output", {}) if isinstance(ecfg.get("native_output", {}), dict) else {}
        path = Path(str(ncfg.get("state_file", "./hnet2mqtt_native_output.json"))).expanduser()
        if not path.is_absolute():
            path = Path(str(self.cfg.get("_config_dir", "."))) / path
        return path

    def _load_native_output_state(self) -> None:
        ecfg = self.cfg.get("energy", {}) if isinstance(self.cfg.get("energy", {}), dict) else {}
        ncfg = ecfg.get("native_output", {}) if isinstance(ecfg.get("native_output", {}), dict) else {}
        if not bool(ncfg.get("persist_state", True)):
            return
        path = self._native_output_state_path()
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and int(data.get("version", 0)) == 1 and isinstance(data.get("days", {}), dict):
                    self.native_output_state = data
        except Exception as exc:
            self.log.warning("Could not load native OP64 output state %s: %s", path, exc)

    def _persist_native_output_state(self, force: bool = False) -> None:
        ecfg = self.cfg.get("energy", {}) if isinstance(self.cfg.get("energy", {}), dict) else {}
        ncfg = ecfg.get("native_output", {}) if isinstance(ecfg.get("native_output", {}), dict) else {}
        if not bool(ncfg.get("persist_state", True)):
            return
        now = time.monotonic()
        interval = float(ncfg.get("persist_interval_seconds", 60))
        if not force and now - self.native_output_last_persist_at < interval:
            return
        path = self._native_output_state_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.native_output_state, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
            self.native_output_last_persist_at = now
        except Exception as exc:
            self.log.warning("Could not persist native OP64 output state %s: %s", path, exc)

    def _native_output_day_bucket(self, day: str) -> Dict[str, Any]:
        days = self.native_output_state.setdefault("days", {})
        bucket = days.setdefault(day, {"total_kwh": 0.0, "buckets": {}})
        if not isinstance(bucket.get("buckets"), dict):
            bucket["buckets"] = {}
        keep_days = int(self.cfg.get("energy", {}).get("history_days", 14))
        for old_day in sorted(days)[:-keep_days]:
            days.pop(old_day, None)
        return bucket

    def _decode_system_output_energy_op64(self, f: List[int]) -> None:
        if not self._is_system_output_energy_op64(f):
            return
        timestamp_raw = frame_hex(f[8:12])
        controller_datetime = self._decode_controller_datetime(f[8:12])
        raw = int(f[16])
        energy_kwh = raw * 0.1
        self.publish(f"{self.prefix}/diagnostic/op64_timestamp_raw", timestamp_raw, force=True)
        self.publish(
            f"{self.prefix}/diagnostic/op64_controller_datetime",
            "" if controller_datetime is None else controller_datetime,
            force=True,
        )
        self.publish(f"{self.prefix}/diagnostic/op64_payload_hex", frame_hex(f[8:-1]), force=True)
        self.publish(f"{self.prefix}/energy/thermal_output_interval_raw", str(raw), force=True)
        self.publish(f"{self.prefix}/energy/thermal_output_interval_kwh", f"{energy_kwh:.1f}", force=True)
        self.publish(
            f"{self.prefix}/energy/thermal_output_bucket_datetime",
            "" if controller_datetime is None else controller_datetime,
            force=True,
        )

        # Do not accumulate a malformed timestamp: retain the live bucket above
        # as raw evidence, but daily assignment requires a valid controller date.
        if controller_datetime is None:
            return
        day = controller_datetime[:10]
        self.native_output_active_day = day
        bucket = self._native_output_day_bucket(day)
        # Controller timestamp is the bucket identity. Identical retransmissions
        # are ignored. If a future controller rewrite changes the raw value at the
        # same minute, replace that bucket and adjust the total by the delta.
        key = controller_datetime
        buckets = bucket["buckets"]
        previous = buckets.get(key)
        previous_kwh = float(previous.get("kwh", 0.0)) if isinstance(previous, dict) else 0.0
        if previous is None or int(previous.get("raw", -1)) != raw:
            buckets[key] = {"raw": raw, "kwh": energy_kwh, "timestamp": controller_datetime}
            bucket["total_kwh"] = round(float(bucket.get("total_kwh", 0.0)) - previous_kwh + energy_kwh, 10)
            self._persist_native_output_state(force=True)
        self._publish_native_output(day=day, force=True)

    def _publish_native_output(self, day: Optional[str] = None, force: bool = False) -> None:
        # Prefer the day encoded by the last OP64 frame. At startup there is no
        # such frame yet, so use the newest persisted controller day. This avoids
        # applying the host/controller one-hour clock offset to historical totals.
        days = self.native_output_state.get("days", {}) if isinstance(self.native_output_state.get("days", {}), dict) else {}
        if day is None:
            day = self.native_output_active_day or (max(days) if days else self._local_day())
        bucket = days.get(day, {}) if isinstance(days.get(day, {}), dict) else {}
        total = float(bucket.get("total_kwh", 0.0))
        self.publish(f"{self.prefix}/energy/thermal_output_today_from_intervals_kwh", f"{total:.1f}", force=force)
        doc = {"day": day, "current": bucket, "history": days, "scale_kwh_per_raw": 0.1}
        self.publish(f"{self.prefix}/energy/thermal_output_native_json", json.dumps(doc, sort_keys=True), force=True)
        self._publish_candidate_energy(force=force)

    def _candidate_energy_profile(self) -> Dict[str, Any]:
        unit_cfg = self.cfg.get("unit", {}) if isinstance(self.cfg.get("unit", {}), dict) else {}
        topology = str(unit_cfg.get("topology", "monobloc")).strip().lower()
        model = str(unit_cfg.get("model", "auto")).strip()
        if topology != "monobloc" or model.lower() in ("", "auto", "unknown", "none"):
            return {}
        return dict(MONOBLOC_PROFILES.get(model, {}))

    def _candidate_energy_setting(self, key: str) -> Optional[float]:
        ecfg = self.cfg.get("energy", {}) if isinstance(self.cfg.get("energy", {}), dict) else {}
        ccfg = ecfg.get("candidate_cop", {}) if isinstance(ecfg.get("candidate_cop", {}), dict) else {}
        value = ccfg.get(key, "auto")
        if value not in (None, "", "auto"):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
        profile_value = self.candidate_energy_profile.get(key) if hasattr(self, "candidate_energy_profile") else None
        try:
            return None if profile_value is None else float(profile_value)
        except (TypeError, ValueError):
            return None

    def _candidate_energy_enabled(self) -> bool:
        ecfg = self.cfg.get("energy", {}) if isinstance(self.cfg.get("energy", {}), dict) else {}
        ccfg = ecfg.get("candidate_cop", {}) if isinstance(ecfg.get("candidate_cop", {}), dict) else {}
        if not bool(ecfg.get("enabled", True) and ccfg.get("enabled", False)):
            return False
        required = ("standby_w", "circulation_w", "fan_fallback_w")
        return all(self._candidate_energy_setting(k) is not None for k in required)

    def _candidate_energy_state_path(self) -> Path:
        ecfg = self.cfg.get("energy", {})
        ccfg = ecfg.get("candidate_cop", {}) if isinstance(ecfg.get("candidate_cop", {}), dict) else {}
        path = Path(str(ccfg.get("state_file", "./hnet2mqtt_candidate_energy.json"))).expanduser()
        if not path.is_absolute():
            path = Path(str(self.cfg.get("_config_dir", "."))) / path
        return path

    def _load_candidate_energy_state(self) -> None:
        ecfg = self.cfg.get("energy", {})
        ccfg = ecfg.get("candidate_cop", {}) if isinstance(ecfg.get("candidate_cop", {}), dict) else {}
        if not bool(ccfg.get("persist_state", True)):
            return
        path = self._candidate_energy_state_path()
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and int(data.get("version", 0)) == 1 and isinstance(data.get("days", {}), dict):
                    self.candidate_energy_state = data
        except Exception as exc:
            self.log.warning("Could not load candidate energy state %s: %s", path, exc)

    def _persist_candidate_energy_state(self, force: bool = False) -> None:
        ecfg = self.cfg.get("energy", {})
        ccfg = ecfg.get("candidate_cop", {}) if isinstance(ecfg.get("candidate_cop", {}), dict) else {}
        if not self._candidate_energy_enabled() or not bool(ccfg.get("persist_state", True)):
            return
        now = time.monotonic()
        interval = float(ccfg.get("persist_interval_seconds", 60))
        if not force and now - self.candidate_energy_last_persist_at < interval:
            return
        path = self._candidate_energy_state_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.candidate_energy_state, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
            self.candidate_energy_last_persist_at = now
        except Exception as exc:
            self.log.warning("Could not persist candidate energy state %s: %s", path, exc)

    def _candidate_accounting_day(self) -> str:
        # Align candidate electrical/residual totals with the controller-dated
        # OP64 thermal day when that day is current/recent. This avoids a known
        # host/controller clock offset from biasing daily native COP around midnight.
        local_day = self._local_day()
        active = self.native_output_active_day if hasattr(self, "native_output_active_day") else ""
        if active:
            try:
                delta = abs((datetime.fromisoformat(local_day) - datetime.fromisoformat(active)).days)
                if delta <= 1:
                    return active
            except ValueError:
                pass
        return local_day

    def _candidate_day_bucket(self, day: Optional[str] = None) -> Dict[str, float]:
        day = day or self._candidate_accounting_day()
        days = self.candidate_energy_state.setdefault("days", {})
        bucket = days.setdefault(day, {
            "op94_kwh": 0.0,
            "circulation_kwh": 0.0,
            "standby_kwh": 0.0,
            "fan_kwh": 0.0,
        })
        keep_days = int(self.cfg.get("energy", {}).get("history_days", 14))
        for old_day in sorted(days)[:-keep_days]:
            days.pop(old_day, None)
        return bucket

    def _candidate_instantaneous_powers(self) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        if not self._candidate_energy_enabled():
            return None, None, None
        aux = self.telemetry.get("aux", {})
        flow_raw = aux.get("water_flow_raw")
        circulation_w = self._candidate_energy_setting("circulation_w")
        standby_w = self._candidate_energy_setting("standby_w")
        base_w: Optional[float] = None
        if flow_raw is not None:
            try:
                base_w = circulation_w if float(flow_raw) > 0 else standby_w
            except (TypeError, ValueError):
                base_w = None

        odu = self.telemetry.get("odu", {})
        freq = odu.get("compressor_frequency_hz")
        fan_fallback_w = self._candidate_energy_setting("fan_fallback_w")
        fan_w = 0.0
        if freq is not None and fan_fallback_w is not None:
            try:
                fan_w = fan_fallback_w if float(freq) > 0 else 0.0
            except (TypeError, ValueError):
                fan_w = 0.0
        residual_w = None if base_w is None else base_w + fan_w
        return base_w, fan_w, residual_w

    def _integrate_candidate_energy(self, now: Optional[float] = None) -> None:
        if not self._candidate_energy_enabled():
            return
        now = time.monotonic() if now is None else now
        day = self._candidate_accounting_day()
        if self.candidate_energy_last_update_at <= 0 or self.candidate_energy_last_day != day:
            self.candidate_energy_last_update_at = now
            self.candidate_energy_last_day = day
            return
        elapsed = now - self.candidate_energy_last_update_at
        self.candidate_energy_last_update_at = now
        if elapsed <= 0 or elapsed > float(self.cfg.get("energy", {}).get("candidate_cop", {}).get("max_integration_gap_seconds", 120)):
            return
        base_w, fan_w, _ = self._candidate_instantaneous_powers()
        bucket = self._candidate_day_bucket()
        if base_w is not None:
            key = "circulation_kwh" if float(self.telemetry.get("aux", {}).get("water_flow_raw", 0) or 0) > 0 else "standby_kwh"
            bucket[key] = float(bucket.get(key, 0.0)) + base_w * elapsed / 3600000.0
        if fan_w is not None and fan_w > 0:
            bucket["fan_kwh"] = float(bucket.get("fan_kwh", 0.0)) + fan_w * elapsed / 3600000.0
        self._persist_candidate_energy_state()

    def _add_op94_candidate_energy(self, energy_wh: float, controller_datetime: Optional[str] = None) -> None:
        if not self._candidate_energy_enabled():
            return
        day = controller_datetime[:10] if controller_datetime else self._candidate_accounting_day()
        bucket = self._candidate_day_bucket(day)
        bucket["op94_kwh"] = float(bucket.get("op94_kwh", 0.0)) + float(energy_wh) / 1000.0
        self._persist_candidate_energy_state()

    def _publish_candidate_energy(self, now: Optional[float] = None, force: bool = False) -> None:
        if not self._candidate_energy_enabled():
            return
        _, fan_w, residual_w = self._candidate_instantaneous_powers()
        accounting_day = self._candidate_accounting_day()
        bucket = self._candidate_day_bucket(accounting_day)
        op94 = float(bucket.get("op94_kwh", 0.0))
        circulation = float(bucket.get("circulation_kwh", 0.0))
        standby = float(bucket.get("standby_kwh", 0.0))
        fan = float(bucket.get("fan_kwh", 0.0))
        corrected = op94 + circulation + standby + fan
        native_days = self.native_output_state.get("days", {}) if hasattr(self, "native_output_state") else {}
        native_day = self.native_output_active_day or accounting_day
        native_bucket = native_days.get(native_day, {}) if isinstance(native_days, dict) else {}
        native_thermal = float(native_bucket.get("total_kwh", 0.0)) if isinstance(native_bucket, dict) else 0.0
        values: Dict[str, Any] = {
            "electrical_energy_op94_today_candidate_kwh": op94,
            "electrical_energy_circulation_today_estimate_kwh": circulation,
            "electrical_energy_standby_today_estimate_kwh": standby,
            "electrical_energy_fan_today_estimate_kwh": fan,
            "electrical_energy_corrected_today_candidate_kwh": corrected,
            "residual_electrical_power_estimate_w": residual_w,
            "fan_power_estimate_w": fan_w,
            "cop_native_op94_candidate": None if op94 <= 0 or native_thermal <= 0 else native_thermal / op94,
            "cop_native_corrected_candidate": None if corrected <= 0 or native_thermal <= 0 else native_thermal / corrected,
        }
        self.telemetry.setdefault("energy", {}).update(values)
        for key, value in values.items():
            topic = f"{self.prefix}/energy/{key}"
            if value is None:
                self.publish(topic, "", retain=True, force=True)
            else:
                self.publish(topic, f"{float(value):.5f}".rstrip("0").rstrip("."), force=force)
        doc = {
            "day": accounting_day,
            "model": str(self.cfg.get("unit", {}).get("model", "auto")),
            "profile": self.candidate_energy_profile,
            "current": bucket,
            "history": self.candidate_energy_state.get("days", {}),
        }
        self.publish(f"{self.prefix}/energy/candidate_energy_json", json.dumps(doc, sort_keys=True), force=True)

    def _energy_state_path(self) -> Path:
        path = Path(str(self.cfg.get("energy", {}).get("state_file", "./hnet2mqtt_energy.json"))).expanduser()
        if not path.is_absolute():
            path = Path(str(self.cfg.get("_config_dir", "."))) / path
        return path

    def _thermal_metering_enabled(self) -> bool:
        ecfg = self.cfg.get("energy", {})
        return bool(ecfg.get("enabled", True) and ecfg.get("thermal_metering_enabled", False))

    def _load_energy_state(self) -> None:
        ecfg = self.cfg.get("energy", {})
        if not self._thermal_metering_enabled() or not ecfg.get("persist_state", True):
            return
        path = self._energy_state_path()
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and int(data.get("version", 0)) == 2 and isinstance(data.get("days", {}), dict):
                    self.energy_state.update(data)
                elif isinstance(data, dict):
                    self.log.warning("Ignoring pre-0.5.1 thermal energy state %s (semantic version %s)", path, data.get("version"))
        except Exception as exc:
            self.log.warning("Could not load energy state %s: %s", path, exc)

    def _persist_energy_state(self, force: bool = False) -> None:
        ecfg = self.cfg.get("energy", {})
        if not self._thermal_metering_enabled() or not ecfg.get("persist_state", True):
            return
        now = time.monotonic()
        interval = float(ecfg.get("persist_interval_seconds", 60))
        if not force and now - self.energy_last_persist_at < interval:
            return
        path = self._energy_state_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.energy_state, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
            self.energy_last_persist_at = now
        except Exception as exc:
            self.log.warning("Could not persist energy state %s: %s", path, exc)

    def _controller_profile_cache_path(self) -> Optional[Path]:
        ccfg = self.cfg.get("controller_profile_cache", {})
        if not isinstance(ccfg, dict) or not ccfg.get("enabled", True):
            return None
        path = Path(str(ccfg.get("path", "./hnet2mqtt_controller_profile.json"))).expanduser()
        if not path.is_absolute():
            path = Path(str(self.cfg.get("_config_dir", "."))) / path
        return path

    def _load_controller_profile_cache(self) -> None:
        path = self._controller_profile_cache_path()
        if path is None or not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            frames = data.get("frames", {}) if isinstance(data, dict) else {}
            loaded = []
            for key, expected_op in (("op60", 0x60), ("op65", 0x65)):
                raw = frames.get(key)
                if not raw:
                    continue
                frame = parse_raw_payload(str(raw))
                if frame and valid_hseries_frame(frame) and len(frame) > 8 and frame[7] == expected_op and self._is_system_supplemental(frame):
                    self.controller_profile_frames[key] = frame_hex(frame)
                    self._decode_system_supplemental(frame, source="cache", persist=False)
                    loaded.append(key.upper())
            if loaded:
                cache_updated_at = data.get("updated_at") if isinstance(data, dict) else None
                cache_origin = data.get("source") if isinstance(data, dict) else None
                for doc in (self.controller_configuration, self.controller_limits):
                    if doc:
                        doc["cache_updated_at"] = cache_updated_at
                        doc["cache_origin"] = cache_origin
                self.log.info("Loaded controller profile cache %s (%s)", path, ", ".join(loaded))
        except Exception as exc:
            self.log.warning("Could not load controller profile cache %s: %s", path, exc)

    def _persist_controller_profile_cache(self) -> None:
        path = self._controller_profile_cache_path()
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            doc = {
                "version": 1,
                "updated_at": datetime.now().astimezone().isoformat(),
                "source": "live_bus",
                "frames": dict(self.controller_profile_frames),
            }
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(doc, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            self.log.warning("Could not persist controller profile cache %s: %s", path, exc)

    def service_presence(self, service: str) -> Optional[bool]:
        if service not in SERVICE_KEYS:
            raise KeyError(service)
        return self.installation_presence.get(service)

    def _service_allowed(self, service: str) -> bool:
        return self.service_presence(service) is not False

    def _service_visible_for_ha(self, service: str) -> bool:
        state = self.service_presence(service)
        return state is True or (state is None and self.installation_publish_unknown)

    def _mark_service_present(self, service: str, source: str, confidence: int = 90) -> bool:
        if service not in SERVICE_KEYS:
            return False
        current = self.installation_presence.get(service)
        if self.installation_explicit.get(service, False):
            if current is False:
                self.publish(
                    f"{self.prefix}/diagnostic/installation_conflict",
                    f"{service}: configured absent but positive evidence from {source}",
                    retain=False, force=True,
                )
            return False
        old_conf = int(self.installation_presence_confidence.get(service, 0))
        if current is True and confidence <= old_conf:
            return False
        self.installation_presence[service] = True
        self.installation_presence_source[service] = source
        self.installation_presence_confidence[service] = int(confidence)
        self.publish_installation(force=True)
        if self.client:
            self.publish_discovery()
        return True

    def _set_service_presence_from_controller(self, service: str, present: bool, source: str, confidence: int) -> bool:
        if service not in SERVICE_KEYS:
            return False
        current = self.installation_presence.get(service)
        if self.installation_explicit.get(service, False):
            if current is not bool(present):
                self.publish(
                    f"{self.prefix}/diagnostic/installation_conflict",
                    f"{service}: config={current} but controller {source}={bool(present)}",
                    retain=False, force=True,
                )
            return False
        old_conf = int(self.installation_presence_confidence.get(service, 0))
        if current is bool(present) and confidence <= old_conf:
            return False
        self.installation_presence[service] = bool(present)
        self.installation_presence_source[service] = source
        self.installation_presence_confidence[service] = int(confidence)
        return True

    def _observe_installation_from_state(self) -> None:
        s = self.state.snapshot()
        for service, key in (("cycle1", "cycle1_enabled"), ("cycle2", "cycle2_enabled"), ("dhw", "dhw_enabled")):
            if bool(s.get(key, False)):
                self._mark_service_present(service, f"system_state:{key}", 98)
        for cycle in (1, 2):
            if any(bool(s.get(f"cycle{cycle}_room{room}_enabled", False)) for room in range(1, 5)):
                self._mark_service_present(f"cycle{cycle}", "room_enable_bitmap", 96)

    def publish_installation(self, force: bool = False) -> None:
        services: Dict[str, Any] = {}
        for service in SERVICE_KEYS:
            value = self.installation_presence.get(service)
            state = "present" if value is True else "absent" if value is False else "unknown"
            services[service] = {
                "state": state,
                "source": self.installation_presence_source.get(service, "unknown"),
                "confidence": int(self.installation_presence_confidence.get(service, 0)),
                "explicit": bool(self.installation_explicit.get(service, False)),
            }
            self.publish(f"{self.prefix}/installation/{service}_present", state.upper(), force=force)
        doc = {
            "services": services,
            "controller_configuration_decode": self.controller_configuration.get("decode", "not_identified"),
            "controller_configuration_source": self.controller_configuration.get("source"),
            "op60_service_flags_raw": self.controller_configuration.get("service_flags_raw"),
            "op60_cycle_flags_raw": self.controller_configuration.get("cycle_flags_raw"),
            "raw_candidates": {
                "idu_configuration_raw": self.telemetry.get("idu", {}).get("idu_configuration_raw"),
                "cycle_mode_raw": self.state.values.get("cycle_mode_raw"),
                "water_pump_config_raw": self.state.values.get("water_pump_config_raw"),
                "room_enable_raw": self.state.values.get("room_enable_raw"),
                "remote_cycle_enable_raw": self.remote_cycle_enable_raw,
            },
            "note": "OP60 can prove Cycle2/DHW/Pool presence or absence; Cycle1 bit 0x40 is currently positive-only evidence",
        }
        payload = json.dumps(doc, sort_keys=True)
        if force or payload != self.installation_last_doc:
            self.installation_last_doc = payload
            self.publish(f"{self.prefix}/diagnostic/installation", payload, force=True)

    def publish_controller_configuration(self, force: bool = False) -> None:
        doc = self.controller_configuration or {"decode": "unknown"}
        payload = json.dumps(doc, sort_keys=True)
        if force or payload != self.controller_configuration_last_doc:
            self.controller_configuration_last_doc = payload
            self.publish(f"{self.prefix}/diagnostic/controller_configuration", payload, force=True)

    def publish_controller_limits(self, force: bool = False) -> None:
        doc = self.controller_limits or {"decode": "unknown"}
        payload = json.dumps(doc, sort_keys=True)
        if force or payload != self.controller_limits_last_doc:
            self.controller_limits_last_doc = payload
            self.publish(f"{self.prefix}/diagnostic/controller_limits", payload, force=True)

    def _effective_control_limit(self, key: str) -> Optional[Dict[str, Any]]:
        configured = self.cfg.get("control", {}).get("limits", {}).get(key)
        lcfg = self.cfg.get("control", {}).get("controller_limits", {})
        if not isinstance(lcfg, dict) or not lcfg.get("prefer_learned", True) or not self.controller_limits:
            return configured
        min_conf = int(lcfg.get("min_confidence", 90))
        use_candidates = bool(lcfg.get("use_candidate_limits", False))
        mode = str(self.state.values.get("mode", "UNKNOWN")).upper()
        learned: Optional[Dict[str, Any]] = None
        if key in ("cycle1_setpoint", "cycle2_setpoint"):
            cycle = "cycle1" if key.startswith("cycle1") else "cycle2"
            if mode == "HEAT":
                learned = self.controller_limits.get(cycle, {}).get("heat")
            elif mode == "COOL" and use_candidates:
                learned = self.controller_limits.get(cycle, {}).get("cool_candidate")
        elif use_candidates and key == "dhw_setpoint":
            learned = self.controller_limits.get("dhw_candidate")
        elif use_candidates and key == "pool_setpoint":
            learned = self.controller_limits.get("pool_candidate")
        if learned and learned.get("valid_range") and int(learned.get("confidence", 0)) >= min_conf:
            return {
                "min": int(learned["min"]), "max": int(learned["max"]),
                "step": int((configured or {}).get("step", 1)), "source": "controller_op65",
            }
        return configured

    def _service_for_command(self, command: str) -> Optional[str]:
        c = command.strip("/").lower()
        if c.startswith("cycle1"):
            return "cycle1"
        if c.startswith("cycle2"):
            return "cycle2"
        if c.startswith("dhw"):
            return "dhw"
        if c.startswith("pool"):
            return "pool"
        return None

    def _field_fresh(self, group: str, key: str, now: float, max_age: float) -> bool:
        ts = self.telemetry_updated_at.get(group, {}).get(key, 0.0)
        return ts > 0 and now - ts <= max_age

    def _infer_active_service(self, now: Optional[float] = None) -> Tuple[str, int, str]:
        now = time.monotonic() if now is None else now
        s = self.state.snapshot()
        idu = self.telemetry.get("idu", {})
        _flow_source, flow = self._candidate_flow(now)
        active_hydraulics = bool(s.get("pump_running", False)) or (isinstance(flow, (int, float)) and flow > 0)
        if not active_hydraulics:
            return "idle", 100, "pump/flow inactive"

        target = idu.get("water_setpoint")
        candidates: List[Tuple[int, str, str]] = []
        if isinstance(target, (int, float)):
            if self._service_allowed("dhw") and bool(s.get("dhw_enabled", False)) and target == s.get("dhw_setpoint"):
                score = 95 + (3 if not s.get("cycle1_enabled") and not s.get("cycle2_enabled") else 0)
                candidates.append((score, "dhw", "IDU target matches DHW setpoint"))
            if self._service_allowed("cycle1") and bool(s.get("cycle1_enabled", False)) and target == s.get("cycle1_setpoint"):
                candidates.append((90, "cycle1", "IDU target matches enabled Cycle1 setpoint"))
            if self._service_allowed("cycle2") and bool(s.get("cycle2_enabled", False)) and target == s.get("cycle2_setpoint"):
                candidates.append((90, "cycle2", "IDU target matches enabled Cycle2 setpoint"))
            if self._service_allowed("pool") and target == s.get("pool_setpoint"):
                pool_shadow = self.remote_cycle_enable_raw
                if pool_shadow is not None and (pool_shadow & CYCLE_ENABLE_POOL):
                    score = 94 if not s.get("dhw_enabled") and not s.get("cycle1_enabled") and not s.get("cycle2_enabled") else 84
                    candidates.append((score, "pool", "IDU target matches pool setpoint and last observed Remote Command has POOL bit 0x08"))
                elif pool_shadow is None:
                    score = 82 if not s.get("dhw_enabled") and not s.get("cycle1_enabled") and not s.get("cycle2_enabled") else 70
                    candidates.append((score, "pool", "IDU target matches pool setpoint; POOL bit is known as 0x08 but current periodic pool-enable state is unknown"))

        if not candidates:
            enabled = [name for name, key in (("dhw", "dhw_enabled"), ("cycle1", "cycle1_enabled"), ("cycle2", "cycle2_enabled")) if self._service_allowed(name) and bool(s.get(key, False))]
            if len(enabled) == 1:
                return enabled[0], 70, "only one decoded service is enabled while hydraulics active"
            return "unknown", 20, "hydraulics active but target/service correlation unavailable"

        candidates.sort(reverse=True)
        best = candidates[0]
        if len(candidates) > 1 and candidates[1][0] >= best[0] - 3:
            return "ambiguous", min(best[0], 50), f"multiple setpoint matches: {best[1]}, {candidates[1][1]}"
        return best[1], min(best[0], 100), best[2]

    def _refresh_derived_operation(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        service, confidence, reason = self._infer_active_service(now)
        self.active_service_candidate = service
        self.active_service_confidence = confidence
        if service in SERVICE_KEYS and confidence >= 90:
            self._mark_service_present(service, "active_service_inference", confidence)
        idu = self.telemetry.get("idu", {})
        tin = idu.get("water_inlet_temperature_candidate")
        tout = idu.get("water_out_temperature_candidate")
        direction = "UNKNOWN"
        temp_max_age = float(self.cfg.get("energy", {}).get("sensor_stale_seconds", 90))
        temps_fresh = all(
            self._field_fresh("idu", key, now, temp_max_age)
            for key in ("water_inlet_temperature_candidate", "water_out_temperature_candidate")
        )
        if temps_fresh and isinstance(tin, (int, float)) and isinstance(tout, (int, float)):
            delta = float(tout) - float(tin)
            if delta > 0.5:
                direction = "HEATING"
            elif delta < -0.5:
                direction = "COOLING"
            else:
                direction = "NEUTRAL"
        active = service not in {"idle", "unknown", "ambiguous"}
        if service == "idle":
            direction = "IDLE"
        d = {
            "active_service_candidate": service,
            "active_service_confidence": confidence,
            "active_service_reason": reason,
            "thermal_direction_candidate": direction,
            "cycle1_active_candidate": service == "cycle1" and active,
            "cycle2_active_candidate": service == "cycle2" and active,
            "dhw_heating_candidate": service == "dhw" and direction == "HEATING",
            "pool_active_candidate": service == "pool" and active,
        }
        self._publish_derived(d)

    def _publish_derived(self, d: Dict[str, Any]) -> None:
        bucket = self.telemetry.setdefault("derived", {})
        changed = {k: v for k, v in d.items() if bucket.get(k) != v}
        if not changed:
            return
        bucket.update(changed)
        for key, value in changed.items():
            if isinstance(value, bool):
                value = "ON" if value else "OFF"
            self.publish(f"{self.prefix}/derived/{key}", str(value))
        doc = dict(bucket)
        doc["timestamp"] = time.time()
        self.publish(f"{self.prefix}/derived/json", json.dumps(doc, sort_keys=True), force=True)

    def _candidate_flow(self, now: Optional[float] = None) -> Tuple[Optional[str], Optional[float]]:
        """Return a candidate L/min flow for the optional hydraulic integrator.

        v0.5.5 corrects the former direct-L/min interpretation of AUX f[40].
        The wire field is retained as water_flow_raw; the default engineering
        approximation is raw*0.1 m3/h, converted here to L/min.
        """
        now = time.monotonic() if now is None else now
        ecfg = self.cfg.get("energy", {})
        max_age = float(ecfg.get("flow_stale_seconds", 60))
        max_flow = float(ecfg.get("max_flow_lpm", 80))

        aux = self.telemetry.get("aux", {})
        if "water_flow_m3h_approx" in aux and self._field_fresh("aux", "water_flow_m3h_approx", now, max_age):
            try:
                flow_lpm = float(aux["water_flow_m3h_approx"]) * 1000.0 / 60.0
            except (TypeError, ValueError):
                flow_lpm = -1.0
            if 0.0 <= flow_lpm <= max_flow:
                return "aux_approx", flow_lpm

        idu = self.telemetry.get("idu", {})
        if "water_flow_raw" in idu and self._field_fresh("idu", "water_flow_raw", now, max_age):
            try:
                scale = float(ecfg.get("flow_scale_lpm_per_raw", 1.0))
                flow_lpm = float(idu["water_flow_raw"]) * scale
            except (TypeError, ValueError):
                flow_lpm = -1.0
            if 0.0 <= flow_lpm <= max_flow:
                return "idu_candidate", flow_lpm
        return None, None

    def _update_flow_candidate(self, now: Optional[float] = None) -> None:
        # Kept only for the optional legacy/experimental thermal integrator.
        # Canonical water flow is published directly under telemetry/aux.
        if not self._thermal_metering_enabled():
            return
        now = time.monotonic() if now is None else now
        source, flow_lpm = self._candidate_flow(now)
        if source is None or flow_lpm is None:
            return
        d = {
            "flow_candidate_l_min": round(flow_lpm, 3),
            "flow_source_candidate": source,
        }
        bucket = self.telemetry.setdefault("energy", {})
        bucket.update(d)
        for key, value in d.items():
            self.publish(f"{self.prefix}/energy/{key}", str(value))

    def _publish_flow_candidate_freshness(self, now: Optional[float] = None, force: bool = False) -> None:
        # Discovery for this legacy experimental signal is withdrawn by default.
        if not self._thermal_metering_enabled():
            return
        now = time.monotonic() if now is None else now
        source, flow_lpm = self._candidate_flow(now)
        fresh = source is not None and flow_lpm is not None
        self.publish(
            f"{self.prefix}/diagnostic/flow_candidate_fresh",
            "ON" if fresh else "OFF",
            force=force,
        )

    def _update_energy(self, now: Optional[float] = None) -> None:
        # Thermal integration is intentionally opt-in in 0.5.2. AUX provides a
        # verified high-cadence water-flow value, but the currently decoded IDU
        # inlet/outlet temperatures are sparse (~hourly on the reference unit),
        # so continuous thermal kWh would otherwise be misleading.
        if not self._thermal_metering_enabled():
            return
        ecfg = self.cfg.get("energy", {})
        now = time.monotonic() if now is None else now
        source, flow_lpm = self._candidate_flow(now)
        idu = self.telemetry.get("idu", {})
        temp_keys = ("water_inlet_temperature_candidate", "water_out_temperature_candidate")
        max_age = float(ecfg.get("sensor_stale_seconds", 90))
        if source is None or flow_lpm is None or not all(
            k in idu and self._field_fresh("idu", k, now, max_age) for k in temp_keys
        ):
            return
        try:
            tin = float(idu["water_inlet_temperature_candidate"])
            tout = float(idu["water_out_temperature_candidate"])
        except (TypeError, ValueError):
            return
        delta_t = tout - tin
        power_kw = 0.0697666666667 * flow_lpm * delta_t
        min_flow = max(0.0, float(ecfg.get("min_valid_flow_lpm", 0.1)))
        max_dt = float(ecfg.get("max_abs_delta_t_c", 30))
        max_power = float(ecfg.get("max_abs_power_kw", 30))
        valid = min_flow <= flow_lpm <= float(ecfg.get("max_flow_lpm", 80)) and abs(delta_t) <= max_dt and abs(power_kw) <= max_power
        if not valid:
            stopped_power = 0.0 if 0 <= flow_lpm < min_flow else None
            self._publish_energy_values(flow_lpm, None, stopped_power, valid=False)
            self.energy_last_sample_at = 0.0
            self.energy_last_power_kw = None
            return

        service, confidence, _ = self._infer_active_service(now)
        if self.energy_last_sample_at and self.energy_last_power_kw is not None:
            elapsed = now - self.energy_last_sample_at
            max_gap = float(ecfg.get("max_sample_gap_seconds", 90))
            if 0 < elapsed <= max_gap:
                net = 0.5 * (self.energy_last_power_kw + power_kw) * elapsed / 3600.0
                delivered = 0.5 * (abs(self.energy_last_power_kw) + abs(power_kw)) * elapsed / 3600.0
                self.energy_state["total_net_kwh"] = float(self.energy_state.get("total_net_kwh", 0.0)) + net
                self.energy_state["total_delivered_kwh"] = float(self.energy_state.get("total_delivered_kwh", 0.0)) + delivered
                day = self._local_day()
                days = self.energy_state.setdefault("days", {})
                bucket = days.setdefault(day, {"delivered_kwh": 0.0, "net_kwh": 0.0, "services": {}})
                bucket["delivered_kwh"] = float(bucket.get("delivered_kwh", 0.0)) + delivered
                bucket["net_kwh"] = float(bucket.get("net_kwh", 0.0)) + net
                bucket.setdefault("services", {})
                service_bucket = service if service == self.energy_last_service and confidence >= int(ecfg.get("service_min_confidence", 70)) else "unknown"
                bucket["services"][service_bucket] = float(bucket["services"].get(service_bucket, 0.0)) + delivered
                keep_days = int(ecfg.get("history_days", 14))
                for old_day in sorted(days)[:-keep_days]:
                    days.pop(old_day, None)
        self.energy_last_sample_at = now
        self.energy_last_power_kw = power_kw
        self.energy_last_service = service
        self._publish_energy_values(flow_lpm, delta_t, power_kw, valid=True)
        self._persist_energy_state()

    def _publish_energy_values(
        self,
        flow_lpm: Optional[float],
        delta_t: Optional[float],
        power_kw: Optional[float],
        valid: bool,
    ) -> None:
        day = self._local_day()
        bucket = self.energy_state.get("days", {}).get(day, {})
        services = bucket.get("services", {}) if isinstance(bucket, dict) else {}
        d: Dict[str, Any] = {
            "valid": valid,
            "flow_candidate_l_min": None if flow_lpm is None else round(flow_lpm, 3),
            "delta_t_candidate_c": None if delta_t is None else round(delta_t, 3),
            "thermal_power_candidate_kw": None if power_kw is None else round(power_kw, 4),
            "thermal_power_abs_candidate_kw": None if power_kw is None else round(abs(power_kw), 4),
            "thermal_energy_today_candidate_kwh": round(float(bucket.get("delivered_kwh", 0.0)), 5) if isinstance(bucket, dict) else 0.0,
            "thermal_energy_net_today_candidate_kwh": round(float(bucket.get("net_kwh", 0.0)), 5) if isinstance(bucket, dict) else 0.0,
            "thermal_energy_total_candidate_kwh": round(float(self.energy_state.get("total_delivered_kwh", 0.0)), 5),
        }
        for service in ("dhw", "cycle1", "cycle2", "pool", "unknown"):
            d[f"{service}_thermal_energy_today_candidate_kwh"] = round(float(services.get(service, 0.0)), 5)
        became_valid = bool(valid and self.telemetry.get("energy", {}).get("valid") is not True)
        self.telemetry["energy"].update(d)
        for key, value in d.items():
            if isinstance(value, bool):
                value = "ON" if value else "OFF"
            elif value is None:
                self.publish(f"{self.prefix}/energy/{key}", "", retain=True, force=True)
                continue
            self.publish(f"{self.prefix}/energy/{key}", str(value))
        daily_doc = {"day": day, "current": bucket, "history": self.energy_state.get("days", {})}
        self.publish(f"{self.prefix}/energy/daily_json", json.dumps(daily_doc, sort_keys=True), force=True)
        if became_valid and self.client:
            self.publish_discovery()

    def _invalidate_stale_energy(self, now: float) -> None:
        if not self._thermal_metering_enabled():
            if self.telemetry.get("energy", {}).get("valid") is True:
                self._publish_energy_values(None, None, None, valid=False)
            self.energy_last_sample_at = 0.0
            self.energy_last_power_kw = None
            return
        if self.telemetry.get("energy", {}).get("valid") is not True:
            return
        ecfg = self.cfg.get("energy", {})
        max_age = float(ecfg.get("sensor_stale_seconds", 90))
        source, flow_lpm = self._candidate_flow(now)
        temp_keys = ("water_inlet_temperature_candidate", "water_out_temperature_candidate")
        if source is not None and flow_lpm is not None and all(self._field_fresh("idu", key, now, max_age) for key in temp_keys):
            return
        self._publish_energy_values(None, None, None, valid=False)
        self.energy_last_sample_at = 0.0
        self.energy_last_power_kw = None

    def physical_remote_present(self, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        timeout = float(self.cfg.get("learning", {}).get("physical_remote_timeout", 90))
        return self.physical_remote_last_seen > 0 and now - self.physical_remote_last_seen < timeout

    def physical_remote_presence_state(self, now: Optional[float] = None) -> str:
        now = time.monotonic() if now is None else now
        if self.physical_remote_present(now):
            return "ON"
        if now < self.virtual_takeover_allowed_at:
            return "UNKNOWN"
        return "OFF"

    def tick(self) -> None:
        if not self.client or not self.connected_at:
            return
        now = time.monotonic()
        self._expire_op93_pending(now)
        self._invalidate_stale_energy(now)
        if now - self.telemetry_freshness_last_publish_at >= 5.0:
            self._publish_telemetry_freshness(now)
            self._publish_op94_freshness(now)
            self._publish_flow_candidate_freshness(now)
            self.telemetry_freshness_last_publish_at = now
        if now - self.capture_last_status_at >= 60.0:
            self.publish_capture_status(force=True)
            self.capture_last_status_at = now
        learning = self.cfg.get("learning", {})
        virtual = self.cfg.get("virtual_remote", {})

        self._tick_transaction(now)
        self._tick_pending_control_refresh(now)

        if now < self.passive_deadline:
            return

        physical = self.physical_remote_present(now)
        self._refresh_firmware_auto_ack_conflict(now)
        takeover_confirmed = now >= self.virtual_takeover_allowed_at
        if getattr(self.cli, "force_virtual_remote", False):
            takeover_confirmed = True
            physical = False
        if getattr(self.cli, "no_virtual_remote", False):
            takeover_confirmed = False

        # Active probing and virtual takeover are deliberately separate.  A short
        # passive test (e.g. --passive-seconds 5) may miss the real Hi-Mit, whose
        # keepalive is much slower.  We may still issue a harmless status probe,
        # but we must not start keepalives or software ACKs until absence has been
        # observed for absence_confirm_seconds (or takeover is explicitly forced).
        self.virtual_remote_active = bool(takeover_confirmed and not physical and virtual.get("enabled", True))
        self.publish(f"{self.prefix}/diagnostic/physical_himit_present", self.physical_remote_presence_state(now))
        self.publish(f"{self.prefix}/diagnostic/virtual_remote_active", "ON" if self.virtual_remote_active else "OFF")

        aux_poll_enabled = bool(virtual.get("aux_poll_enabled", False))
        aux_poll_safe = self._firmware_auto_ack_aux_enabled()
        aux_poll_active = bool(self.virtual_remote_active and aux_poll_enabled and aux_poll_safe)
        self.publish(
            f"{self.prefix}/diagnostic/aux_poll_active",
            "ON" if aux_poll_active else "OFF",
        )
        if self.virtual_remote_active and aux_poll_enabled and not aux_poll_safe:
            if not self.aux_poll_safety_reported:
                self.log.critical(
                    "AUX polling is configured but firmware_auto_ack_aux is OFF; "
                    "refusing 0x2F polls because 0x79 responses require a fast local ACK"
                )
                self.aux_poll_safety_reported = True
        else:
            self.aux_poll_safety_reported = False

        if self.cli.no_active_probe or not learning.get("active_probe", True):
            return

        status_age = now - self.state.last_status_at if self.state.last_status_at else 1e9
        probe_interval = float(learning.get("probe_interval", 10))
        max_attempts = int(learning.get("probe_attempts", 3))

        # Initial bootstrap when no System Controller status has been seen.
        # Send at most one frame per tick/startup phase.
        if not self.state.last_status_at and self.probe_attempts < max_attempts and now - self.last_probe_at >= probe_interval:
            self.send_status_request(reason="bootstrap")
            self.probe_attempts += 1
            self.last_probe_at = now
            self.last_periodic_status_at = now
            return

        # In confirmed virtual mode, mimic the Hi-Mit keepalive and periodically
        # refresh status.  Stagger these operations so they never burst together.
        if self.virtual_remote_active:
            keepalive_interval = float(virtual.get("keepalive_interval", 30))
            poll_interval = float(virtual.get("status_poll_interval", 60))
            min_gap = float(virtual.get("min_tx_gap", 1.0))
            if now - self.last_tx_at < min_gap:
                return
            if self.last_keepalive_at == 0.0:
                self.last_keepalive_at = now
            if self.last_periodic_status_at == 0.0:
                self.last_periodic_status_at = now
            if self.last_aux_poll_at == 0.0:
                # The physical Hi-Mit polled AUX about every 12 seconds. Start
                # one cycle promptly after safe virtual takeover is confirmed.
                self.last_aux_poll_at = now - float(virtual.get("aux_poll_interval", 12.0))
            if now - self.last_keepalive_at >= keepalive_interval:
                self.send_keepalive()
                self.last_keepalive_at = now
                return
            if status_age >= poll_interval and now - self.last_periodic_status_at >= poll_interval:
                self.send_status_request(reason="periodic")
                self.last_periodic_status_at = now
                return
            aux_poll_interval = max(5.0, float(virtual.get("aux_poll_interval", 12.0)))
            transaction_running = bool(self.transaction and self.transaction.result == "running")
            if (
                aux_poll_active
                and not transaction_running
                and not self.pending_control_after_refresh
                and now - self.last_aux_poll_at >= aux_poll_interval
            ):
                self.send_aux_status_request()
                self.last_aux_poll_at = now
                return

    def send_raw(self, payload_without_checksum: List[int], reason: str = "") -> None:
        if not self.client:
            return
        wire = with_hseries_checksum(payload_without_checksum)
        wire_hex = frame_hex(wire)
        command = "W" + frame_hex(payload_without_checksum)
        if self.capture.include_commands:
            self.capture.write(
                "bus_tx_intent",
                reason=reason,
                command=command,
                wire_hex=wire_hex,
                dry_run=bool(self.cli.dry_run),
            )
        if self.cli.dry_run:
            self.log.warning("DRY RUN TX %s (%s)", command, reason)
            return
        # Track an echo only for a frame that was actually handed to P1P2/W.
        sent_at = time.monotonic()
        self.tx_echoes.append((wire_hex, sent_at))
        self.tx_echoes = self.tx_echoes[-32:]
        self.tx_origin_history.append((wire_hex, sent_at, reason))
        self.tx_origin_history = self.tx_origin_history[-128:]
        self.client.publish(self.mqtt_cfg.get("write_topic", "P1P2/W"), command, qos=1, retain=False)
        self.last_tx_at = sent_at
        self.log.info("TX %s (%s)", command, reason)

    def send_status_request(self, reason: str = "manual") -> None:
        src = self.addresses.get("remote_system")
        if src is None:
            self.log.error("No remote_system source address available")
            return
        payload = [src, 0x00, 0x09, 0xCA, 0xA0, 0x01, 0x01, 0x61]
        self.pending_request = ("system", src, time.monotonic())
        self.send_raw(payload, f"status_request:{reason}")

    def send_keepalive(self) -> None:
        src = self.addresses.get("remote_system")
        if src is None:
            return
        payload = [src, 0x00, 0x09, 0xCA, 0xA0, 0xFF, 0xFF, 0xF1]
        self.send_raw(payload, "himit_keepalive")

    def send_aux_status_request(self) -> None:
        src = self.addresses.get("remote_aux")
        if src is None:
            self.log.error("No remote_aux source address available")
            return
        # Exact physical Hi-Mit request observed on the reference bus:
        # 2F 00 0A CA A0 01 01 6C 00 0C (last byte is generated checksum).
        payload = [src, 0x00, 0x0A, 0xCA, 0xA0, 0x01, 0x01, 0x6C, 0x00]
        self.pending_request = ("aux", src, time.monotonic())
        self.send_raw(payload, "aux_status_request")

    def send_ack(self) -> None:
        src = self.addresses.get("remote_system")
        if src is None:
            return
        self.send_raw([src, 0x06], "controller_ack")

    def _firmware_auto_ack_enabled(self) -> bool:
        return bool(self.cfg.get("virtual_remote", {}).get("firmware_auto_ack", False))

    def _firmware_auto_ack_aux_enabled(self) -> bool:
        return bool(self.cfg.get("virtual_remote", {}).get("firmware_auto_ack_aux", False))

    def _refresh_firmware_auto_ack_conflict(self, now: Optional[float] = None, report: bool = False) -> bool:
        """Publish the current (not latched) firmware/physical-remote conflict state."""
        now = time.monotonic() if now is None else now
        firmware_ack_enabled = bool(
            self._firmware_auto_ack_enabled() or self._firmware_auto_ack_aux_enabled()
        )
        active = bool(firmware_ack_enabled and self.physical_remote_present(now))
        self.publish(
            f"{self.prefix}/diagnostic/firmware_auto_ack_conflict",
            "ON" if active else "OFF",
        )
        if active and report and not self.firmware_auto_ack_conflict_reported:
            self.log.critical(
                "Another Hi-Mit remote role is active while firmware auto-ACK is enabled; "
                "disconnect/stop the other remote to avoid ACK collisions"
            )
            self.firmware_auto_ack_conflict_reported = True
        elif not active:
            self.firmware_auto_ack_conflict_reported = False
        return active

    def _maybe_ack_controller_frame(self, controller_src: int) -> None:
        virtual_cfg = self.cfg.get("virtual_remote", {})
        if not virtual_cfg.get("enabled", True):
            return
        # When the ATmega HNET_MONITORACK patch is installed, the ACK is emitted
        # locally in a few milliseconds. Never add a second MQTT-path ACK.
        if self._firmware_auto_ack_enabled():
            return
        if not self.virtual_remote_active:
            return
        if self.physical_remote_present():
            return
        if not virtual_cfg.get("mqtt_ack_experimental", False):
            return
        # Retained only as a diagnostic fallback. Measurements on the current
        # installation show that MQTT round-trip latency is too high for HBS.
        self.send_ack()

    def _tx_echo_timeout_seconds(self) -> float:
        value = float(self.cfg.get("virtual_remote", {}).get("tx_echo_timeout_seconds", 15.0))
        return max(0.5, min(value, 120.0))

    def _tx_echo_slow_threshold_seconds(self) -> float:
        value = float(self.cfg.get("virtual_remote", {}).get("tx_echo_slow_threshold_seconds", 3.0))
        return max(0.0, min(value, self._tx_echo_timeout_seconds()))

    def _self_origin_timeout_seconds(self) -> float:
        value = float(self.cfg.get("virtual_remote", {}).get("self_origin_window_seconds", 60.0))
        return max(self._tx_echo_timeout_seconds(), min(value, 300.0))

    def _recent_self_origin_reason(self, frame: List[int], now: float) -> Optional[str]:
        target = frame_hex(frame)
        cutoff = now - self._self_origin_timeout_seconds()
        kept: List[Tuple[str, float, str]] = []
        reason: Optional[str] = None
        for expected, ts, why in self.tx_origin_history:
            if ts < cutoff:
                continue
            kept.append((expected, ts, why))
            if expected == target:
                reason = why or "local_tx"
        self.tx_origin_history = kept
        return reason

    def _consume_tx_echo(self, frame: List[int], now: float) -> bool:
        h = frame_hex(frame)
        cutoff = now - self._tx_echo_timeout_seconds()
        kept: List[Tuple[str, float]] = []
        found = False
        for expected, ts in self.tx_echoes:
            if ts < cutoff:
                continue
            if not found and expected == h:
                found = True
                latency_ms = max(0.0, now - ts) * 1000.0
                self.tx_echo_last_latency_ms = latency_ms
                self.tx_echo_max_latency_ms = max(self.tx_echo_max_latency_ms, latency_ms)
                if latency_ms > self._tx_echo_slow_threshold_seconds() * 1000.0:
                    self.tx_echo_slow_count += 1
                continue
            kept.append((expected, ts))
        self.tx_echoes = kept
        return found

    def _is_own_recent_ack(self, src: int, now: float) -> bool:
        target = f"{src:02X}06"
        return any(expected == target and now - ts < self._tx_echo_timeout_seconds() for expected, ts in self.tx_echoes)

    @staticmethod
    def _system_parameter_pairs(frame: List[int]) -> List[Tuple[int, int]]:
        """Return (parameter_id, raw_value) pairs for OP61/OP63 evidence."""
        if len(frame) == 48 and frame[7] == 0x61 and frame[8] == 0x3E:
            return [(param_id, int(frame[9 + param_id])) for param_id in range(38)]
        if len(frame) >= 12 and frame[7] == 0x63 and frame[8] == 0x3E:
            data = frame[9:-1]
            if len(data) % 2:
                return []
            return [(int(data[i]), int(data[i + 1])) for i in range(0, len(data), 2)]
        return []

    def _log_system_parameter_changes(
        self, frame: List[int], before: Dict[str, Any], changed: Dict[str, Any], *, initial_full: bool = False
    ) -> None:
        """Emit experiment-friendly parameter ID/name/old/new logs."""
        if initial_full:
            return
        via = f"OP{frame[7]:02X}" if len(frame) > 7 else "unknown"
        for param_id, value in self._system_parameter_pairs(frame):
            name = PARAM_NAMES.get(param_id, f"param_{param_id}_raw")
            if name not in changed:
                continue
            self.log.info(
                "System parameter change via %s: param_id=%d name=%s old=%r new=%d",
                via, param_id, name, before.get(name), value,
            )

    @staticmethod
    def _raw_param_id(key: str) -> Optional[int]:
        m = re.fullmatch(r"param_(\d+)_raw", key)
        return None if m is None else int(m.group(1))

    def _control_preservation_guard_reasons(
        self, snapshot: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        """Return active state that v0.5.5 cannot yet prove it preserves on write."""
        s = self.state.snapshot() if snapshot is None else snapshot
        reasons: List[str] = []
        # Water ECO bits are now decoded, but existing validated v0.5.2
        # regression frames legitimately contain low CYCLE MODE bits. Do not
        # turn those alone into a write blocker until Remote Command preservation
        # has been tested explicitly. Room ECO and still-unmapped parameters do
        # remain guarded because v0.5.5 has no proven write representation.
        room_eco = int(s.get("room_eco_mode_raw", 0) or 0)
        if room_eco:
            reasons.append(f"room_eco_mode_raw=0x{room_eco:02X}")
        # Auto Heat is now decoded from System parameter 22 bit 0x08, but the
        # original controller write frame has not been identified.  Do not risk
        # clearing an active mode with an unrelated Remote Command.
        if bool(s.get("auto_heat_enabled", False)):
            reasons.append("auto_heat_enabled=ON")
        for key, value in sorted(s.items()):
            param_id = self._raw_param_id(key)
            if param_id is None or param_id < 23:
                continue
            try:
                raw = int(value)
            except (TypeError, ValueError):
                continue
            if raw:
                reasons.append(f"p{param_id}=0x{raw:02X}")
        return reasons

    def _publish_control_preservation_guard(self) -> None:
        reasons = self._control_preservation_guard_reasons()
        active = bool(reasons)
        self.publish(
            f"{self.prefix}/diagnostic/control_preservation_guard_active",
            "ON" if active else "OFF",
        )
        self.publish(
            f"{self.prefix}/diagnostic/control_preservation_guard_detail",
            json.dumps({"active": active, "reasons": reasons}, sort_keys=True),
            force=True,
        )

    def _assert_control_preservation_safe(self, snapshot: Dict[str, Any]) -> None:
        if not bool(self.cfg.get("control", {}).get("block_on_unmapped_state", True)):
            return
        reasons = self._control_preservation_guard_reasons(snapshot)
        if reasons:
            raise RuntimeError(
                "write blocked by preservation guard; active state is not yet proven "
                "safe to preserve in Remote Command: " + ", ".join(reasons)
            )

    def build_remote_command(
        self, changes: Dict[str, Any], lock_on: bool = True, base_snapshot: Optional[Dict[str, Any]] = None
    ) -> List[int]:
        """Build a 47-byte Remote Command payload (CRC is appended by Arnold).

        lock_on=True uses WRITE_LOCK1=0x1F and WRITE_LOCK2=0xFF.
        lock_on=False uses 0/0 and is the mandatory ownership-release frame.
        """
        s = dict(base_snapshot) if base_snapshot is not None else self.state.snapshot()
        required = [
            "mode_raw", "cycle1_setpoint", "cycle2_setpoint", "dhw_setpoint", "pool_setpoint",
            "room_enable_raw", "dhw_status_raw",
        ]
        missing = [k for k in required if k not in s]
        for cycle in (1, 2):
            for room in range(1, 5):
                key = f"cycle{cycle}_room{room}_setpoint"
                if key not in s:
                    missing.append(key)
        if missing:
            raise RuntimeError("State not synchronized; missing: " + ", ".join(sorted(set(missing))))

        mode_raw = int(s["mode_raw"])
        mode_control = 0
        for bit in (0x40, 0x08, 0x04):
            if mode_raw & bit:
                mode_control = bit
                break
        cycle_enable = mode_raw & (CYCLE_ENABLE_C1 | CYCLE_ENABLE_C2)
        if int(s.get("dhw_status_raw", 0)) & 0x80:
            cycle_enable |= CYCLE_ENABLE_DHW

        # Explicitly absent services are forced OFF in every Remote Command.
        for service, bit in (("cycle1", CYCLE_ENABLE_C1), ("cycle2", CYCLE_ENABLE_C2), ("dhw", CYCLE_ENABLE_DHW)):
            if self.service_presence(service) is False:
                cycle_enable &= ~bit

        # Pool is the fourth CYCLE ENABLE bit (mask 0x08). If the installation
        # profile explicitly says Pool is absent, 0x08 is safely forced to zero.
        # Otherwise preserve the last physical Remote Command shadow; if that
        # state is unknown, fail safe rather than clearing a real Pool by accident.
        pool_presence = self.service_presence("pool")
        if pool_presence is False:
            cycle_enable &= ~CYCLE_ENABLE_POOL
        else:
            if self.remote_cycle_enable_raw is None:
                raise RuntimeError(
                    "Pool enable state is unknown (CYCLE ENABLE bit 4 / 0x08); "
                    "set installation.services.pool=false if no pool is installed, or wait for a physical Remote Command shadow"
                )
            if self.remote_cycle_enable_raw & CYCLE_ENABLE_POOL:
                cycle_enable |= CYCLE_ENABLE_POOL

        if "mode" in changes:
            mode_name = str(changes["mode"]).upper()
            if mode_name not in MODE_BITS:
                raise ValueError("mode must be HEAT, COOL or AUTO")
            mode_control = MODE_BITS[mode_name]
        for key, bit in (("cycle1_enabled", CYCLE_ENABLE_C1), ("cycle2_enabled", CYCLE_ENABLE_C2), ("dhw_enabled", CYCLE_ENABLE_DHW)):
            if key in changes:
                if bool(changes[key]):
                    cycle_enable |= bit
                else:
                    cycle_enable &= ~bit

        c1 = int(changes.get("cycle1_setpoint", s["cycle1_setpoint"]))
        c2 = int(changes.get("cycle2_setpoint", s["cycle2_setpoint"]))
        dhw = int(changes.get("dhw_setpoint", s["dhw_setpoint"]))
        pool = int(changes.get("pool_setpoint", s["pool_setpoint"]))
        room_mask = int(s["room_enable_raw"])

        for cycle in (1, 2):
            for room in range(1, 5):
                key = f"cycle{cycle}_room{room}_enabled"
                if key in changes:
                    bit = (room - 1) * 2 + (cycle - 1)
                    if bool(changes[key]):
                        room_mask |= 1 << bit
                    else:
                        room_mask &= ~(1 << bit)

        room_values: Dict[Tuple[int, int], int] = {}
        for cycle in (1, 2):
            for room in range(1, 5):
                key = f"cycle{cycle}_room{room}_setpoint"
                room_values[(cycle, room)] = int(changes.get(key, s[key]))

        src = self.addresses.get("remote_system")
        if src is None:
            raise RuntimeError("remote_system source address is unknown")

        out = [
            src, 0x00, 0x30, 0xCA, 0xA0, 0x01, 0x01, 0x6B, 0x3E,
            0x1F if lock_on else 0x00, mode_control, 0xFF if lock_on else 0x00,
            c1, c2, dhw, pool, cycle_enable, 0x00,
            room_values[(1, 1)], room_values[(2, 1)],
            room_values[(1, 2)], room_values[(2, 2)],
            room_values[(1, 3)], room_values[(2, 3)],
            room_values[(1, 4)], room_values[(2, 4)],
            room_mask,
        ]
        while len(out) < 47:
            out.append(0x00)
        if len(out) != 47:
            raise AssertionError("Remote command payload must be 47 bytes before checksum")
        return out

    def handle_command(self, command: str, payload: str) -> None:
        command = command.strip("/").lower()
        if command in {"status", "status_request"}:
            self.send_status_request(reason="mqtt")
            return
        if not self.cfg.get("control", {}).get("enabled", False):
            self.log.warning("Ignoring control command %s: control.enabled=false", command)
            return
        try:
            if command in {"release_lock", "unlock"}:
                self.start_release_lock(command, payload)
                return
            service = self._service_for_command(command)
            if service is not None and self.service_presence(service) is False:
                raise RuntimeError(f"{SERVICE_LABELS[service]} is configured absent; command rejected")
            changes: Dict[str, Any]
            if command in {"cycle1", "cycle2", "dhw"}:
                val = self._parse_onoff(payload)
                changes = {f"{command}_enabled": val}
            elif command == "mode":
                changes = {"mode": payload.strip().upper()}
            elif command in {"cycle1_setpoint", "cycle2_setpoint", "dhw_setpoint", "pool_setpoint"}:
                value = int(float(payload))
                self._check_limit(command, value)
                changes = {command: value}
            elif re.fullmatch(r"cycle[12]_room[1-4]", command):
                changes = {f"{command}_enabled": self._parse_onoff(payload)}
            elif re.fullmatch(r"cycle[12]_room[1-4]_setpoint", command):
                value = int(float(payload))
                self._check_limit("room_setpoint", value)
                changes = {command: value}
            else:
                self.log.warning("Unknown command topic: %s", command)
                return
            self.start_control_transaction(command, payload, changes)
        except Exception as exc:
            self.log.error("Command %s=%r rejected: %s", command, payload, exc)
            self.publish(f"{self.prefix}/diagnostic/last_command_error", str(exc), retain=False, force=True)

    def _state_matches_changes(self, changes: Dict[str, Any], snapshot: Optional[Dict[str, Any]] = None) -> bool:
        s = self.state.snapshot() if snapshot is None else snapshot
        for key, expected in changes.items():
            state_key = "mode" if key == "mode" else key
            if state_key not in s:
                return False
            actual = s[state_key]
            if isinstance(expected, bool):
                if bool(actual) != expected:
                    return False
            elif isinstance(expected, str):
                if str(actual).upper() != expected.upper():
                    return False
            else:
                if int(actual) != int(expected):
                    return False
        return True

    def _queue_control_after_refresh(self, command: str, payload: str, changes: Dict[str, Any], reason: str) -> None:
        if self.pending_control_after_refresh is not None:
            pending = self.pending_control_after_refresh
            raise RuntimeError(f"control {pending['command']} is already waiting for a fresh status")
        queued_at = time.monotonic()
        self.pending_control_after_refresh = {
            "command": command,
            "payload": payload,
            "changes": dict(changes),
            "queued_at": queued_at,
            "reason": reason,
        }
        self.publish(f"{self.prefix}/diagnostic/last_command_result", "waiting_fresh_status", retain=False, force=True)
        self.publish(
            f"{self.prefix}/diagnostic/pending_control",
            json.dumps(self.pending_control_after_refresh, sort_keys=True),
            retain=False, force=True,
        )
        self.send_status_request(reason=f"prewrite_refresh:{command}:{reason}")

    def _tick_pending_control_refresh(self, now: float) -> None:
        pending = self.pending_control_after_refresh
        if pending is None:
            return
        cfg = self.cfg.get("control", {}).get("transaction", {})
        timeout = float(cfg.get("refresh_wait_timeout", 5.0))
        settle = float(cfg.get("post_status_chain_settle_seconds", 0.15))
        queued_at = float(pending["queued_at"])
        if now - queued_at >= timeout:
            self.pending_control_after_refresh = None
            error = "fresh status/control response chain not completed before timeout"
            self.log.error("Queued control %s failed: %s", pending["command"], error)
            self.publish(f"{self.prefix}/diagnostic/last_command_error", error, retain=False, force=True)
            self.publish(f"{self.prefix}/diagnostic/last_command_result", "refresh_timeout", retain=False, force=True)
            self.publish(f"{self.prefix}/diagnostic/pending_control", "", retain=False, force=True)
            return
        # Require a full OP61 newer than the queued command and then allow the
        # OP61->OP65/OP60 chained response to go quiet before transmitting.
        if not self.state_synchronized or self.state.last_status_at < queued_at:
            return
        if self.last_system_controller_event_at <= 0 or now - self.last_system_controller_event_at < settle:
            return
        if self.transaction and self.transaction.result == "running":
            return
        self.pending_control_after_refresh = None
        self.publish(f"{self.prefix}/diagnostic/pending_control", "", retain=False, force=True)
        try:
            self.start_control_transaction(
                str(pending["command"]),
                str(pending["payload"]),
                dict(pending["changes"]),
                refreshed=True,
            )
        except Exception as exc:
            self.log.error("Queued control %s rejected after refresh: %s", pending["command"], exc)
            self.publish(f"{self.prefix}/diagnostic/last_command_error", str(exc), retain=False, force=True)
            self.publish(f"{self.prefix}/diagnostic/last_command_result", "rejected_after_refresh", retain=False, force=True)

    def start_control_transaction(
        self, command: str, payload: str, changes: Dict[str, Any], refreshed: bool = False
    ) -> None:
        if self.transaction and self.transaction.result == "running":
            raise RuntimeError(f"control transaction {self.transaction.txid} already active")
        if not self.virtual_remote_active and not getattr(self.cli, "force_virtual_remote", False):
            raise RuntimeError("virtual remote is not active; physical Hi-Mit absence has not been confirmed")
        base = self.state.snapshot()
        tx_cfg = self.cfg.get("control", {}).get("transaction", {})
        max_age = float(tx_cfg.get("max_status_age_seconds", 5.0))
        always_refresh = bool(tx_cfg.get("always_refresh_before_write", False))
        age = time.monotonic() - self.state.last_status_at if self.state.last_status_at else 1e9
        if not refreshed and (always_refresh or not base or not self.state.last_status_at or age > max_age):
            reason = "always" if always_refresh else "stale_or_unsynchronized"
            self._queue_control_after_refresh(command, payload, changes, reason)
            return
        if not base or not self.state.last_status_at:
            raise RuntimeError("state is not synchronized after requested refresh")
        if age > max_age and not refreshed:
            raise RuntimeError(f"state is {age:.1f}s old")
        if bool(base.get("controller_locked", False)):
            raise RuntimeError("controller is already remote-locked; use cmd/release_lock first")
        if self._state_matches_changes(changes, base):
            self.log.info("Control %s=%s is already satisfied; no bus write", command, payload)
            self.publish(f"{self.prefix}/diagnostic/last_command_result", "noop", retain=False, force=True)
            return
        self._assert_control_preservation_safe(base)
        controller = self.addresses.get("system_controller")
        if controller is None:
            raise RuntimeError("system_controller address is unknown")
        locked = self.build_remote_command(changes, lock_on=True, base_snapshot=base)
        self.transaction_seq += 1
        tx = ControlTransaction(
            txid=self.transaction_seq, command=command, requested_payload=payload, changes=dict(changes),
            base_state=base, started_at=time.monotonic(), controller_addr=controller,
        )
        self.transaction = tx
        self._publish_transaction()
        self.send_raw(locked, f"tx#{tx.txid}:locked_command:{command}={payload}")

    def start_release_lock(self, command: str = "release_lock", payload: str = "") -> None:
        if not self.virtual_remote_active and not getattr(self.cli, "force_virtual_remote", False):
            raise RuntimeError("virtual remote is not active; physical Hi-Mit absence has not been confirmed")
        if self.transaction and self.transaction.result == "running":
            raise RuntimeError(f"control transaction {self.transaction.txid} already active")
        base = self.state.snapshot()
        if not base or not self.state.last_status_at:
            raise RuntimeError("state is not synchronized; cannot construct safe unlock frame")
        max_age = float(self.cfg.get("control", {}).get("transaction", {}).get("max_status_age_seconds", 5.0))
        age = time.monotonic() - self.state.last_status_at
        if age > max_age:
            self.send_status_request(reason="preunlock_refresh")
            raise RuntimeError(f"state is {age:.1f}s old; fresh status requested before unlock")
        controller = self.addresses.get("system_controller")
        if controller is None:
            raise RuntimeError("system_controller address is unknown")
        self.transaction_seq += 1
        tx = ControlTransaction(
            txid=self.transaction_seq, command=command, requested_payload=payload, changes={},
            base_state=base, started_at=time.monotonic(), controller_addr=controller,
            phase="unlock_sent", target_confirmed=True, unlock_sent_at=time.monotonic(),
        )
        self.transaction = tx
        self._publish_transaction()
        unlock = self.build_remote_command({}, lock_on=False, base_snapshot=base)
        self.send_raw(unlock, f"tx#{tx.txid}:manual_unlock")

    def _handle_transaction_ack(self, ack_src: int, now: float) -> None:
        tx = self.transaction
        if not tx or tx.result != "running" or tx.controller_addr != ack_src:
            return
        if tx.phase in {"command_sent", "waiting_target"}:
            tx.command_ack = True
            tx.phase = "waiting_target"
        elif tx.phase == "unlock_sent":
            tx.unlock_ack = True
        tx.last_controller_event_at = now
        self._publish_transaction()

    def _transaction_observe_state(self, changed: Dict[str, Any], controller_src: int, now: float) -> None:
        tx = self.transaction
        if not tx or tx.result != "running" or tx.controller_addr != controller_src:
            return
        tx.last_controller_event_at = now
        if tx.phase in {"command_sent", "waiting_target"}:
            tx.target_confirmed = self._state_matches_changes(tx.changes)
            if tx.command_ack:
                tx.phase = "waiting_target"
        if tx.phase == "unlock_sent":
            snap = self.state.snapshot()
            if int(snap.get("write_lock1", -1)) == 0 and int(snap.get("write_lock2", -1)) == 0:
                self._finish_transaction("success" if tx.target_confirmed else "unlock_only")
                return
        self._publish_transaction()

    def _send_transaction_unlock(self, reason: str, prefer_desired: bool) -> None:
        tx = self.transaction
        if not tx or tx.result != "running":
            return
        # If the requested target was observed, preserve it in the unlock frame.
        # Otherwise build from the freshest observed state so the fail-safe unlock
        # does not impose an unconfirmed requested change.
        base = self.state.snapshot()
        changes = tx.changes if prefer_desired and tx.target_confirmed else {}
        unlock = self.build_remote_command(changes, lock_on=False, base_snapshot=base)
        tx.phase = "unlock_sent"
        tx.unlock_sent_at = time.monotonic()
        tx.unlock_retries += 1
        self._publish_transaction()
        self.send_raw(unlock, f"tx#{tx.txid}:unlock:{reason}")

    def _tick_transaction(self, now: float) -> None:
        tx = self.transaction
        if not tx or tx.result != "running":
            return
        cfg = self.cfg.get("control", {}).get("transaction", {})
        settle = float(cfg.get("unlock_settle_seconds", 0.20))
        command_timeout = float(cfg.get("command_timeout", 1.20))
        unlock_timeout = float(cfg.get("unlock_confirm_timeout", 1.00))
        max_unlock_attempts = int(cfg.get("unlock_attempts", 2))

        if tx.phase in {"command_sent", "waiting_target"}:
            last_event = tx.last_controller_event_at or tx.started_at
            if tx.target_confirmed and now - last_event >= settle:
                self._send_transaction_unlock("target_confirmed", prefer_desired=True)
                return
            if now - tx.started_at >= command_timeout:
                tx.error = "target not confirmed before timeout; forcing lock release"
                self._send_transaction_unlock("command_timeout_failsafe", prefer_desired=False)
                return

        if tx.phase == "unlock_sent" and now - tx.unlock_sent_at >= unlock_timeout:
            snap = self.state.snapshot()
            if int(snap.get("write_lock1", -1)) == 0 and int(snap.get("write_lock2", -1)) == 0:
                self._finish_transaction("success" if tx.target_confirmed else "unlock_only")
                return
            if tx.unlock_retries < max_unlock_attempts:
                tx.error = "unlock not confirmed; retrying"
                self._send_transaction_unlock("unlock_retry", prefer_desired=tx.target_confirmed)
                return
            tx.error = "CRITICAL: unlock could not be confirmed"
            self._finish_transaction("failed_unlock_unconfirmed")
            # Ask for a fresh status, but do not loop on unlock forever.
            self.send_status_request(reason="unlock_unconfirmed")

    def _finish_transaction(self, result: str) -> None:
        tx = self.transaction
        if not tx:
            return
        tx.result = result
        tx.phase = "complete" if result in {"success", "unlock_only"} else "failed"
        self.last_transaction = tx.jsonable()
        self._publish_transaction(force=True)
        self.publish(f"{self.prefix}/diagnostic/last_transaction", json.dumps(self.last_transaction, sort_keys=True), force=True)
        self.publish(f"{self.prefix}/diagnostic/last_command_result", result, retain=False, force=True)
        self.log.info("Control transaction #%d finished: %s", tx.txid, result)

    def _publish_transaction(self, force: bool = False) -> None:
        tx = self.transaction
        if not tx:
            return
        self.publish(
            f"{self.prefix}/diagnostic/transaction",
            json.dumps(tx.jsonable(), sort_keys=True), retain=False, force=True if force else True,
        )

    @staticmethod
    def _parse_onoff(value: str) -> bool:
        s = value.strip().lower()
        if s in {"on", "1", "true", "yes"}:
            return True
        if s in {"off", "0", "false", "no"}:
            return False
        raise ValueError("Expected ON or OFF")

    def _check_limit(self, key: str, value: int) -> None:
        limits = self._effective_control_limit(key)
        if not limits:
            return
        lo = int(limits["min"])
        hi = int(limits["max"])
        if not lo <= value <= hi:
            source = str(limits.get("source", "configured"))
            raise ValueError(f"{key}={value} outside {source} range {lo}..{hi}")

    def publish_state(self, changed: Dict[str, Any], full: bool) -> None:
        snap = self.state.snapshot()
        keys = snap.keys() if full else changed.keys()
        for key in keys:
            if key in snap:
                value = snap[key]
                if isinstance(value, bool):
                    value = "ON" if value else "OFF"
                param_id = self._raw_param_id(key)
                retain = False if param_id is not None and param_id > 37 else None
                self.publish(f"{self.prefix}/state/{key}", str(value), retain=retain)
        doc = dict(snap)
        doc["system_controller"] = self._addr_hex(self.addresses.get("system_controller"))
        doc["remote_system"] = self._addr_hex(self.addresses.get("remote_system"))
        doc["timestamp"] = time.time()
        self.publish(f"{self.prefix}/state/json", json.dumps(doc, sort_keys=True), force=True)
        if "mode" in changed and self.controller_limits and self.client:
            self.publish_discovery()

    def publish_addresses(self, force: bool = False) -> None:
        self.publish(
            f"{self.prefix}/diagnostic/addresses",
            json.dumps(self.addresses.as_jsonable(), sort_keys=True),
            force=force,
        )

    @staticmethod
    def _addr_hex(addr: Optional[int]) -> Optional[str]:
        return None if addr is None else f"0x{addr:02X}"

    def publish_capture_status(self, force: bool = False) -> None:
        doc = self.capture.status()
        self.publish(
            f"{self.prefix}/diagnostic/capture",
            json.dumps(doc, sort_keys=True),
            force=force,
        )

    def publish(self, topic: str, payload: str, retain: Optional[bool] = None, force: bool = False) -> None:
        if not self.client:
            return
        payload = str(payload)
        if not force and self.last_published.get(topic) == payload:
            return
        if retain is None:
            retain = bool(self.mqtt_cfg.get("retain", True))
        qos = int(self.mqtt_cfg.get("qos", 0))
        self.client.publish(topic, payload, qos=qos, retain=retain)
        self.last_published[topic] = payload
        if self.capture.include_decoded_mqtt:
            is_discovery = topic.startswith("homeassistant/")
            if not is_discovery or self.capture.include_discovery:
                self.capture.write(
                    "mqtt_publish",
                    topic=topic,
                    payload=payload,
                    qos=qos,
                    retain=bool(retain),
                )

    def publish_discovery(self) -> None:
        if not self.client or not self.cfg.get("home_assistant", {}).get("discovery", True):
            return
        ha = self.cfg.get("home_assistant", {})
        dp = str(ha.get("discovery_prefix", "homeassistant")).rstrip("/")
        node = str(ha.get("node_id", "hisense_hnet"))
        availability = f"{self.prefix}/availability"
        device = {
            "identifiers": [node],
            "name": ha.get("device_name", "Hisense H-NET"),
            "manufacturer": "Hisense",
            "model": "H-NET via P1P2MQTT",
            "sw_version": VERSION,
        }

        def topic_for(component: str, object_id: str) -> str:
            return f"{dp}/{component}/{node}/{object_id}/config"

        def tombstone(component: str, object_id: str) -> None:
            # Empty retained discovery config removes entities created by older
            # versions when a service is explicitly absent in this installation.
            self.publish(topic_for(component, object_id), "", retain=True, force=True)

        def entity(component: str, object_id: str, cfg: Dict[str, Any], service: Optional[str] = None) -> None:
            if service is not None and not self._service_visible_for_ha(service):
                tombstone(component, object_id)
                return
            cfg = dict(cfg)
            extra_availability = cfg.pop("_availability_topic", None)
            body = {
                "name": cfg.pop("name"),
                "unique_id": f"{node}_{object_id}",
                "availability_topic": availability,
                "device": device,
                **cfg,
            }
            if body.get("entity_category") == "diagnostic" and "enabled_by_default" not in body:
                body["enabled_by_default"] = False
            if extra_availability:
                body.pop("availability_topic", None)
                body["availability"] = [
                    {"topic": availability, "payload_available": "online", "payload_not_available": "offline"},
                    {"topic": str(extra_availability), "payload_available": "ON", "payload_not_available": "OFF"},
                ]
                body["availability_mode"] = "all"
            self.publish(topic_for(component, object_id), json.dumps(body), retain=True, force=True)

        publish_unobserved_telemetry = bool(ha.get("publish_unobserved_telemetry", False))

        def telemetry_entity(
            component: str,
            object_id: str,
            cfg: Dict[str, Any],
            group: str,
            key: str,
            service: Optional[str] = None,
        ) -> None:
            if not publish_unobserved_telemetry:
                value = self.telemetry.get(group, {}).get(key)
                if value is None:
                    tombstone(component, object_id)
                    return
            if group in TELEMETRY_FIELDS:
                cfg = dict(cfg)
                cfg["_availability_topic"] = f"{self.prefix}/diagnostic/{group}_telemetry_fresh"
            entity(component, object_id, cfg, service=service)

        for key, name in [
            ("mode", "Mode"),
            ("cycle_mode_raw", "Cycle mode raw"),
            ("error_code", "Error code"),
            ("water_pump_config_raw", "Water pump config raw"),
        ]:
            entity("sensor", key, {"name": name, "state_topic": f"{self.prefix}/state/{key}"})

        for service, key, name in [
            ("cycle1", "cycle1_setpoint", "Cycle 1 water setpoint"),
            ("cycle2", "cycle2_setpoint", "Cycle 2 water setpoint"),
            ("dhw", "dhw_setpoint", "DHW setpoint"),
            ("pool", "pool_setpoint", "Pool setpoint"),
        ]:
            entity("sensor", key, {
                "name": name,
                "state_topic": f"{self.prefix}/state/{key}",
                "unit_of_measurement": "°C",
                "device_class": "temperature",
            }, service=service)

        for service, key, name in [
            ("cycle1", "cycle1_enabled", "Cycle 1"),
            ("cycle2", "cycle2_enabled", "Cycle 2"),
            ("dhw", "dhw_enabled", "DHW"),
        ]:
            entity("binary_sensor", key, {
                "name": name,
                "state_topic": f"{self.prefix}/state/{key}",
                "payload_on": "ON",
                "payload_off": "OFF",
            }, service=service)
        for key, name in [
            ("pump_running", "Pump"),
            ("controller_locked", "Remote controller lock"),
            ("cycle1_water_eco_enabled", "Cycle 1 Water ECO"),
            ("cycle2_water_eco_enabled", "Cycle 2 Water ECO"),
            ("auto_heat_enabled", "Auto Heat"),
            ("quiet_mode_enabled", "Quiet Mode"),
            ("night_mode_enabled", "Night Mode"),
        ]:
            entity("binary_sensor", key, {
                "name": name,
                "state_topic": f"{self.prefix}/state/{key}",
                "payload_on": "ON",
                "payload_off": "OFF",
            })

        entity("sensor", "addresses", {
            "name": "H-NET role addresses",
            "state_topic": f"{self.prefix}/diagnostic/addresses",
            "value_template": "{{ value_json.system_controller.address_hex | default('unknown') }}",
            "json_attributes_topic": f"{self.prefix}/diagnostic/addresses",
            "entity_category": "diagnostic",
        })
        entity("sensor", "firmware_auto_ack_seen_count", {
            "name": "Firmware auto ACK count",
            "state_topic": f"{self.prefix}/diagnostic/firmware_auto_ack_seen_count",
            "entity_category": "diagnostic",
        })
        entity("sensor", "tx_echo_latency_ms", {
            "name": "Last TX echo latency",
            "state_topic": f"{self.prefix}/diagnostic/tx_echo_latency_ms",
            "unit_of_measurement": "ms",
            "entity_category": "diagnostic",
        })
        entity("sensor", "tx_echo_max_latency_ms", {
            "name": "Maximum TX echo latency",
            "state_topic": f"{self.prefix}/diagnostic/tx_echo_max_latency_ms",
            "unit_of_measurement": "ms",
            "entity_category": "diagnostic",
        })
        entity("sensor", "tx_echo_slow_count", {
            "name": "Slow TX echo count",
            "state_topic": f"{self.prefix}/diagnostic/tx_echo_slow_count",
            "entity_category": "diagnostic",
        })
        entity("sensor", "tx_echo_window_seconds", {
            "name": "TX echo recognition window",
            "state_topic": f"{self.prefix}/diagnostic/tx_echo_window_seconds",
            "unit_of_measurement": "s",
            "entity_category": "diagnostic",
        })
        entity("sensor", "tx_echo_suppressed", {
            "name": "Suppressed TX echo count",
            "state_topic": f"{self.prefix}/diagnostic/tx_echo_suppressed",
            "entity_category": "diagnostic",
        })
        entity("sensor", "self_origin_suppressed", {
            "name": "Suppressed self-origin frame count",
            "state_topic": f"{self.prefix}/diagnostic/self_origin_suppressed",
            "entity_category": "diagnostic",
        })
        entity("sensor", "self_origin_window_seconds", {
            "name": "Self-origin recognition window",
            "state_topic": f"{self.prefix}/diagnostic/self_origin_window_seconds",
            "unit_of_measurement": "s",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "firmware_auto_ack", {
            "name": "Firmware auto ACK",
            "state_topic": f"{self.prefix}/diagnostic/firmware_auto_ack",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "firmware_auto_ack_configured", {
            "name": "Firmware auto ACK configured",
            "state_topic": f"{self.prefix}/diagnostic/firmware_auto_ack_configured",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "firmware_auto_ack_aux_configured", {
            "name": "Firmware AUX auto ACK configured",
            "state_topic": f"{self.prefix}/diagnostic/firmware_auto_ack_aux_configured",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "aux_poll_active", {
            "name": "AUX polling active",
            "state_topic": f"{self.prefix}/diagnostic/aux_poll_active",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "physical_himit_present", {
            "name": "Physical Hi-Mit present",
            "state_topic": f"{self.prefix}/diagnostic/physical_himit_present",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "firmware_auto_ack_conflict", {
            "name": "Firmware auto ACK conflict",
            "state_topic": f"{self.prefix}/diagnostic/firmware_auto_ack_conflict",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "virtual_remote_active", {
            "name": "Virtual Hi-Mit active",
            "state_topic": f"{self.prefix}/diagnostic/virtual_remote_active",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("sensor", "firmware_auto_ack_aux_seen_count", {
            "name": "Firmware AUX auto ACK count",
            "state_topic": f"{self.prefix}/diagnostic/firmware_auto_ack_aux_seen_count",
            "entity_category": "diagnostic",
        })
        entity("sensor", "aux_status_seen_count", {
            "name": "AUX status count",
            "state_topic": f"{self.prefix}/diagnostic/aux_status_seen_count",
            "entity_category": "diagnostic",
        })
        entity("sensor", "installation", {
            "name": "Installation profile",
            "state_topic": f"{self.prefix}/diagnostic/installation",
            "value_template": "{{ value_json.controller_configuration_decode | default('unknown') }}",
            "json_attributes_topic": f"{self.prefix}/diagnostic/installation",
            "entity_category": "diagnostic",
        })
        entity("sensor", "controller_configuration", {
            "name": "Controller configuration",
            "state_topic": f"{self.prefix}/diagnostic/controller_configuration",
            "value_template": "{{ value_json.decode | default('unknown') }}",
            "json_attributes_topic": f"{self.prefix}/diagnostic/controller_configuration",
            "entity_category": "diagnostic",
        })
        entity("sensor", "controller_limits", {
            "name": "Controller limits",
            "state_topic": f"{self.prefix}/diagnostic/controller_limits",
            "value_template": "{{ value_json.decode | default('unknown') }}",
            "json_attributes_topic": f"{self.prefix}/diagnostic/controller_limits",
            "entity_category": "diagnostic",
        })
        entity("sensor", "capture", {
            "name": "Capture recorder",
            "state_topic": f"{self.prefix}/diagnostic/capture",
            "value_template": "{{ 'ON' if value_json.enabled else 'OFF' }}",
            "json_attributes_topic": f"{self.prefix}/diagnostic/capture",
            "entity_category": "diagnostic",
        })
        entity("sensor", "last_transaction", {
            "name": "Last control transaction",
            "state_topic": f"{self.prefix}/diagnostic/last_transaction",
            "value_template": "{{ value_json.result | default('unknown') }}",
            "json_attributes_topic": f"{self.prefix}/diagnostic/last_transaction",
            "entity_category": "diagnostic",
        })

        for group, label in [
            ("system", "System"), ("aux", "AUX"), ("idu", "IDU"),
            ("odu", "ODU"), ("odu_controller", "ODU controller"),
        ]:
            entity("sensor", f"{group}_last_seen_age_seconds", {
                "name": f"{label} telemetry age",
                "state_topic": f"{self.prefix}/diagnostic/{group}_last_seen_age_seconds",
                "unit_of_measurement": "s",
                "entity_category": "diagnostic",
            })
            entity("binary_sensor", f"{group}_telemetry_fresh", {
                "name": f"{label} telemetry fresh",
                "state_topic": f"{self.prefix}/diagnostic/{group}_telemetry_fresh",
                "payload_on": "ON",
                "payload_off": "OFF",
                "entity_category": "diagnostic",
            })

        entity("sensor", "op93_controller_datetime", {
            "name": "Controller date/time",
            "state_topic": f"{self.prefix}/diagnostic/op93_controller_datetime",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "op94_timestamp_matches_op93", {
            "name": "OP94 timestamp matches OP93",
            "state_topic": f"{self.prefix}/diagnostic/op94_timestamp_matches_op93",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        entity("sensor", "op94_interval_seconds", {
            "name": "OP94 observed interval",
            "state_topic": f"{self.prefix}/diagnostic/op94_interval_seconds",
            "unit_of_measurement": "s",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "op94_interval_valid", {
            "name": "OP94 interval near nominal",
            "state_topic": f"{self.prefix}/diagnostic/op94_interval_valid",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })
        # Removed in 0.5.1: cadence is observed, but there is no longer a
        # derived electrical-power calculation requiring a power basis.
        tombstone("sensor", "op94_power_basis_seconds")
        entity("sensor", "op94_last_seen_age_seconds", {
            "name": "OP94 age",
            "state_topic": f"{self.prefix}/diagnostic/op94_last_seen_age_seconds",
            "unit_of_measurement": "s",
            "entity_category": "diagnostic",
        })
        entity("binary_sensor", "op94_fresh", {
            "name": "OP94 fresh",
            "state_topic": f"{self.prefix}/diagnostic/op94_fresh",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })

        # Telemetry confirmed or explicitly marked candidate by protocol notes.
        for group, key, name, service in [
            ("aux", "water_temperature", "Water temperature", None),
            ("aux", "dhw_temperature", "DHW temperature", "dhw"),
            ("idu", "ambient_temperature_candidate", "IDU ambient temperature (candidate)", None),
            ("idu", "water_inlet_temperature_candidate", "Water inlet temperature (candidate)", None),
            ("idu", "phex_out_temperature", "PHEX outlet temperature", None),
            ("idu", "water_setpoint", "Active water setpoint", None),
            ("idu", "gas_temperature_candidate", "IDU gas temperature (candidate)", None),
            ("idu", "liquid_temperature_candidate", "IDU liquid temperature (candidate)", None),
            ("odu", "outdoor_temperature", "Outdoor temperature", None),
            ("odu", "evap_gas_temperature", "Evaporator gas temperature", None),
            ("odu", "discharge_temperature", "Discharge temperature", None),

        ]:
            telemetry_entity("sensor", f"{group}_{key}", {
                "name": name,
                "state_topic": f"{self.prefix}/telemetry/{group}/{key}",
                "unit_of_measurement": "°C",
                "device_class": "temperature",
            }, group, key, service=service)
        # v0.5.5 live canonical IDU temperatures from the sparse event stream.
        for key, name in [
            ("gas_temperature", "IDU gas temperature"),
            ("liquid_temperature", "IDU liquid temperature"),
            ("dhw_temperature", "DHW temperature"),
            ("phex_out_temperature", "PHEX outlet temperature"),
            ("water_inlet_temperature", "Water inlet temperature"),
        ]:
            telemetry_entity("sensor", f"idu_{key}", {
                "name": name,
                "state_topic": f"{self.prefix}/telemetry/idu/{key}",
                "unit_of_measurement": "°C",
                "device_class": "temperature",
                "state_class": "measurement",
            }, "idu", key)
        telemetry_entity("sensor", "idu_active_water_target", {
            "name": "Active water target",
            "state_topic": f"{self.prefix}/telemetry/idu/active_water_target",
            "unit_of_measurement": "°C",
            "device_class": "temperature",
            "state_class": "measurement",
        }, "idu", "active_water_target")
        telemetry_entity("sensor", "idu_thermal_output_0a_raw", {
            "name": "IDU thermal output 0x0A raw",
            "state_topic": f"{self.prefix}/telemetry/idu/thermal_output_0a_raw",
            "entity_category": "diagnostic",
        }, "idu", "thermal_output_0a_raw")

        # Canonical AUX measurements from Alessio's decoded OP6C layout.
        telemetry_entity("sensor", "aux_water_flow_raw", {
            "name": "Water flow raw",
            "state_topic": f"{self.prefix}/telemetry/aux/water_flow_raw",
            "entity_category": "diagnostic",
        }, "aux", "water_flow_raw")
        telemetry_entity("sensor", "aux_water_flow_m3h_approx", {
            "name": "Water flow approximate",
            "state_topic": f"{self.prefix}/telemetry/aux/water_flow_m3h_approx",
            "unit_of_measurement": "m³/h",
            "state_class": "measurement",
            "entity_category": "diagnostic",
        }, "aux", "water_flow_m3h_approx")
        tombstone("sensor", "aux_water_flow_l_min")
        telemetry_entity("sensor", "aux_wp1_pwm_command_percent", {
            "name": "WP1 PWM command",
            "state_topic": f"{self.prefix}/telemetry/aux/wp1_pwm_command_percent",
            "unit_of_measurement": "%",
            "state_class": "measurement",
            "entity_category": "diagnostic",
        }, "aux", "wp1_pwm_command_percent")

        # v0.5.1 AUX compatibility aliases are removed in 0.5.2: Alessio's
        # canonical WATER FLOW and WP1 PWM-command names are now established.
        tombstone("sensor", "aux_water_pump_speed_raw")
        for group, key, name in [
            ("idu", "requested_pump_pwm_raw", "Requested pump PWM raw"),
            ("idu", "water_flow_raw", "IDU water flow raw"),
        ]:
            telemetry_entity("sensor", f"{group}_{key}", {
                "name": name,
                "state_topic": f"{self.prefix}/telemetry/{group}/{key}",
                "entity_category": "diagnostic",
            }, group, key)
        telemetry_entity("sensor", "idu_water_flow_m3h_approx", {
            "name": "IDU water flow approximate",
            "state_topic": f"{self.prefix}/telemetry/idu/water_flow_m3h_approx",
            "unit_of_measurement": "m³/h",
            "state_class": "measurement",
            "entity_category": "diagnostic",
        }, "idu", "water_flow_m3h_approx")

        # Canonical ODU F2 fields. Alessio's public layout is authoritative for
        # this Hi-Therma platform; old v0.5.0 candidate entities are tombstoned
        # so their historically mis-decoded values cannot contaminate graphs.
        for key, name, unit in [
            ("compressor_frequency_hz", "Compressor frequency", "Hz"),
            ("compressor_current_a", "Compressor current", "A"),
            ("evo_percent", "EVO opening", "%"),
        ]:
            cfg = {
                "name": name,
                "state_topic": f"{self.prefix}/telemetry/odu/{key}",
                "unit_of_measurement": unit,
                "state_class": "measurement",
            }
            telemetry_entity("sensor", f"odu_{key}", cfg, "odu", key)
        for old_key in (
            "frequency_candidate_raw", "current_candidate_raw", "evo_candidate_raw",
            "outdoor_temperature_candidate", "evap_gas_temperature_candidate",
            "discharge_temperature_candidate",
        ):
            tombstone("sensor", f"odu_{old_key}")

        if publish_unobserved_telemetry or self.telemetry.get("odu", {}).get("op94_value_raw") is not None:
            entity("sensor", "odu_op94_value_raw", {
                "name": "OP94 value raw",
                "state_topic": f"{self.prefix}/telemetry/odu/op94_value_raw",
                "_availability_topic": f"{self.prefix}/diagnostic/op94_fresh",
                "entity_category": "diagnostic",
            })
        else:
            tombstone("sensor", "odu_op94_value_raw")
        tombstone("sensor", "odu_op94_interval_raw")

        # Native OP93/OP94 diagnostics. These are diagnostic-by-default; the
        # candidate engineering units below remain explicitly labelled candidate.
        for object_id, name, topic, unit in [
            ("op93_seen_count", "OP93 request count", "op93_seen_count", None),
            ("op93_interval_seconds", "OP93 request interval", "op93_interval_seconds", "s"),
            ("op94_paired_count", "OP94 paired response count", "op94_paired_count", None),
            ("op94_missing_response_count", "OP94 missing response count", "op94_missing_response_count", None),
            ("op94_unpaired_response_count", "OP94 unpaired response count", "op94_unpaired_response_count", None),
            ("op94_response_latency_ms", "OP94 response latency", "op94_response_latency_ms", "ms"),
            ("op94_bucket_basis_seconds", "OP94 bucket basis", "op94_bucket_basis_seconds", "s"),
        ]:
            cfg = {
                "name": name,
                "state_topic": f"{self.prefix}/diagnostic/{topic}",
                "entity_category": "diagnostic",
            }
            if unit:
                cfg["unit_of_measurement"] = unit
            entity("sensor", object_id, cfg)
        entity("binary_sensor", "op94_bucket_basis_valid", {
            "name": "OP94 bucket basis valid",
            "state_topic": f"{self.prefix}/diagnostic/op94_bucket_basis_valid",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })

        entity("sensor", "energy_electrical_energy_interval_candidate_wh", {
            "name": "Estimated electrical energy interval candidate",
            "state_topic": f"{self.prefix}/energy/electrical_energy_interval_candidate_wh",
            "unit_of_measurement": "Wh",
            "device_class": "energy",
            "entity_category": "diagnostic",
            "_availability_topic": f"{self.prefix}/energy/op94_candidate_valid",
        })
        entity("sensor", "energy_electrical_power_avg_candidate_w", {
            "name": "Estimated electrical power average candidate",
            "state_topic": f"{self.prefix}/energy/electrical_power_avg_candidate_w",
            "unit_of_measurement": "W",
            "device_class": "power",
            "state_class": "measurement",
            "entity_category": "diagnostic",
            "_availability_topic": f"{self.prefix}/diagnostic/op94_bucket_basis_valid",
        })
        entity("binary_sensor", "energy_op94_candidate_valid", {
            "name": "OP94 electrical candidate valid",
            "state_topic": f"{self.prefix}/energy/op94_candidate_valid",
            "payload_on": "ON",
            "payload_off": "OFF",
            "entity_category": "diagnostic",
        })

        for key, name in [
            ("active_service_candidate", "Active service candidate"),
            ("active_service_confidence", "Active service confidence"),
            ("active_service_reason", "Active service reason"),
            ("thermal_direction_candidate", "Thermal direction candidate"),
        ]:
            entity("sensor", f"derived_{key}", {
                "name": name,
                "state_topic": f"{self.prefix}/derived/{key}",
            })
        for service, key, name in [
            ("cycle1", "cycle1_active_candidate", "Cycle 1 active candidate"),
            ("cycle2", "cycle2_active_candidate", "Cycle 2 active candidate"),
            ("dhw", "dhw_heating_candidate", "DHW heating candidate"),
            ("pool", "pool_active_candidate", "Pool active candidate"),
        ]:
            entity("binary_sensor", f"derived_{key}", {
                "name": name,
                "state_topic": f"{self.prefix}/derived/{key}",
                "payload_on": "ON",
                "payload_off": "OFF",
            }, service=service)

        # The old energy/flow_candidate_* entities remain withdrawn. AUX OP6C
        # now publishes the wire value as water_flow_raw plus an explicitly
        # approximate/quantized engineering conversion.
        tombstone("sensor", "energy_flow_candidate_l_min")
        tombstone("sensor", "energy_flow_source_candidate")
        tombstone("binary_sensor", "flow_candidate_fresh")

        for key, name, unit, device_class, state_class, diagnostic in [
            ("thermal_output_interval_raw", "Native Output bucket raw", None, None, "measurement", True),
            ("thermal_output_interval_kwh", "Native thermal Output interval", "kWh", None, None, True),
            ("thermal_output_today_from_intervals_kwh", "Native thermal Output today from intervals", "kWh", "energy", "total_increasing", False),
        ]:
            cfg = {"name": name, "state_topic": f"{self.prefix}/energy/{key}"}
            if diagnostic:
                cfg["entity_category"] = "diagnostic"
            if unit:
                cfg["unit_of_measurement"] = unit
            if device_class:
                cfg["device_class"] = device_class
            if state_class:
                cfg["state_class"] = state_class
            entity("sensor", f"energy_{key}", cfg)
        entity("sensor", "energy_thermal_output_bucket_datetime", {
            "name": "Native thermal Output bucket datetime",
            "state_topic": f"{self.prefix}/energy/thermal_output_bucket_datetime",
            "entity_category": "diagnostic",
        })

        # v0.5.7 semantic cleanup: old names implied stronger precision or a
        # disproved instantaneous-power mapping. Keep them tombstoned.
        for old_object in (
            "energy_thermal_output_today_kwh",
            "energy_thermal_power_0a_candidate_kw",
            "energy_thermal_energy_0a_today_candidate_kwh",
            "energy_cop_op94_candidate",
            "energy_cop_corrected_candidate",
            "odu_idu_liquid_temperature_candidate",
            "odu_odu_event_idu_liquid_temperature_candidate",
            "idu_water_out_temperature",
        ):
            tombstone("sensor", old_object)

        candidate_enabled = self._candidate_energy_enabled()
        candidate_entities = [
            ("electrical_energy_op94_today_candidate_kwh", "OP94 electrical energy today candidate", "kWh", "energy", "total_increasing"),
            ("electrical_energy_circulation_today_estimate_kwh", "Circulation electrical energy today estimate", "kWh", "energy", "total_increasing"),
            ("electrical_energy_standby_today_estimate_kwh", "Standby electrical energy today estimate", "kWh", "energy", "total_increasing"),
            ("electrical_energy_fan_today_estimate_kwh", "Outdoor fan electrical energy today estimate", "kWh", "energy", "total_increasing"),
            ("electrical_energy_corrected_today_candidate_kwh", "Corrected electrical energy today candidate", "kWh", "energy", "total_increasing"),
            ("residual_electrical_power_estimate_w", "Residual electrical power estimate", "W", "power", "measurement"),
            ("fan_power_estimate_w", "Outdoor fan power estimate", "W", "power", "measurement"),
            ("cop_native_op94_candidate", "COP using native Output and OP94 candidate", None, None, "measurement"),
            ("cop_native_corrected_candidate", "COP using native Output and corrected electrical candidate", None, None, "measurement"),
        ]
        for key, name, unit, device_class, state_class in candidate_entities:
            object_id = f"energy_{key}"
            if not candidate_enabled:
                tombstone("sensor", object_id)
                continue
            cfg = {"name": name, "state_topic": f"{self.prefix}/energy/{key}", "entity_category": "diagnostic"}
            if unit:
                cfg["unit_of_measurement"] = unit
            if device_class:
                cfg["device_class"] = device_class
            if state_class:
                cfg["state_class"] = state_class
            telemetry_entity("sensor", object_id, cfg, "energy", key)

        thermal_enabled = self._thermal_metering_enabled()
        if thermal_enabled:
            entity("binary_sensor", "energy_valid", {
                "name": "Thermal metering valid",
                "state_topic": f"{self.prefix}/energy/valid",
                "payload_on": "ON",
                "payload_off": "OFF",
                "entity_category": "diagnostic",
            })
        else:
            tombstone("binary_sensor", "energy_valid")

        thermal_entities = [
            (None, "delta_t_candidate_c", "Water delta T candidate", "°C", True, None),
            (None, "thermal_power_candidate_kw", "Thermal power candidate", "kW", True, None),
            (None, "thermal_power_abs_candidate_kw", "Absolute thermal power candidate", "kW", True, "diagnostic"),
            (None, "thermal_energy_today_candidate_kwh", "Thermal energy today candidate", "kWh", False, None),
            (None, "thermal_energy_net_today_candidate_kwh", "Net thermal energy today candidate", "kWh", False, "diagnostic"),
            (None, "thermal_energy_total_candidate_kwh", "Total thermal energy candidate", "kWh", False, None),
            ("dhw", "dhw_thermal_energy_today_candidate_kwh", "DHW thermal energy today candidate", "kWh", False, None),
            ("cycle1", "cycle1_thermal_energy_today_candidate_kwh", "Cycle 1 thermal energy today candidate", "kWh", False, None),
            ("cycle2", "cycle2_thermal_energy_today_candidate_kwh", "Cycle 2 thermal energy today candidate", "kWh", False, None),
            ("pool", "pool_thermal_energy_today_candidate_kwh", "Pool thermal energy today candidate", "kWh", False, None),
            (None, "unknown_thermal_energy_today_candidate_kwh", "Unclassified thermal energy today candidate", "kWh", False, "diagnostic"),
        ]
        for service, key, name, unit, instantaneous, category in thermal_entities:
            object_id = f"energy_{key}"
            if not thermal_enabled:
                tombstone("sensor", object_id)
                continue
            cfg = {"name": name, "state_topic": f"{self.prefix}/energy/{key}", "unit_of_measurement": unit}
            if instantaneous:
                cfg["_availability_topic"] = f"{self.prefix}/energy/valid"
            if category:
                cfg["entity_category"] = category
            if unit == "kWh":
                cfg["device_class"] = "energy"
                cfg["state_class"] = "total" if "net_" in key else "total_increasing"
            elif unit == "kW":
                cfg["device_class"] = "power"
                cfg["state_class"] = "measurement"
            elif unit == "°C":
                cfg["device_class"] = "temperature"
                cfg["state_class"] = "measurement"
            telemetry_entity("sensor", object_id, cfg, "energy", key, service=service)

        # v0.5.0 used stronger 5-minute Wh/kW names. Keep those historical
        # object IDs tombstoned; 0.5.2 uses new explicitly-candidate entities
        # backed by paired OP93 window timing and the larger validation corpus.
        tombstone("sensor", "energy_electrical_energy_5min_candidate_wh")
        tombstone("sensor", "energy_electrical_power_5min_candidate_kw")

        controls = bool(self.cfg.get("control", {}).get("enabled", False))
        for service, key, name in [("cycle1", "cycle1", "Cycle 1 control"), ("cycle2", "cycle2", "Cycle 2 control"), ("dhw", "dhw", "DHW control")]:
            if controls:
                state_key = f"{key}_enabled"
                entity("switch", key, {
                    "name": name,
                    "state_topic": f"{self.prefix}/state/{state_key}",
                    "command_topic": f"{self.prefix}/cmd/{key}",
                    "payload_on": "ON",
                    "payload_off": "OFF",
                }, service=service)
            else:
                tombstone("switch", key)

        if controls:
            entity("select", "mode_control", {
                "name": "Operating mode",
                "state_topic": f"{self.prefix}/state/mode",
                "command_topic": f"{self.prefix}/cmd/mode",
                "options": ["HEAT", "COOL", "AUTO"],
            })
            entity("button", "release_lock", {
                "name": "Release remote lock",
                "command_topic": f"{self.prefix}/cmd/release_lock",
                "payload_press": "RELEASE",
                "entity_category": "diagnostic",
            })
        else:
            tombstone("select", "mode_control")
            tombstone("button", "release_lock")

        for service, key, name in [
            ("cycle1", "cycle1_setpoint", "Cycle 1 water setpoint control"),
            ("cycle2", "cycle2_setpoint", "Cycle 2 water setpoint control"),
            ("dhw", "dhw_setpoint", "DHW setpoint control"),
            ("pool", "pool_setpoint", "Pool setpoint control"),
        ]:
            object_id = f"{key}_control"
            lim = self._effective_control_limit(key)
            if controls and lim:
                entity("number", object_id, {
                    "name": name,
                    "state_topic": f"{self.prefix}/state/{key}",
                    "command_topic": f"{self.prefix}/cmd/{key}",
                    "min": int(lim["min"]),
                    "max": int(lim["max"]),
                    "step": int(lim.get("step", 1)),
                    "unit_of_measurement": "°C",
                    "device_class": "temperature",
                }, service=service)
            else:
                tombstone("number", object_id)

    def run(self) -> None:
        client = self.setup_mqtt()
        broker = self.cli.broker or self.mqtt_cfg["broker"]
        port = self.cli.port or int(self.mqtt_cfg.get("port", 1883))
        self.log.info("hnet2mqtt %s connecting to %s:%s", VERSION, broker, port)
        client.connect(broker, port, keepalive=int(self.mqtt_cfg.get("keepalive", 60)))
        client.loop_start()
        try:
            while self.running:
                with self.lock:
                    self.tick()
                time.sleep(0.1)
        finally:
            try:
                # Never knowingly exit while a control transaction may have left
                # WRITE_LOCK1/2 asserted.  This is best-effort; the bridge must
                # still be connected for the frame to reach the bus.
                if self.transaction and self.transaction.result == "running" and self.cfg.get("control", {}).get("enabled", False):
                    try:
                        snap = self.state.snapshot()
                        if snap:
                            self.send_raw(self.build_remote_command({}, lock_on=False, base_snapshot=snap), "shutdown_emergency_unlock")
                            time.sleep(0.25)
                    except Exception as exc:
                        self.log.error("Emergency unlock on shutdown failed: %s", exc)
                self._persist_energy_state(force=True)
                self._persist_candidate_energy_state(force=True)
                self._persist_native_output_state(force=True)
                self.capture.write("session_stop", reason="shutdown")
                self.publish(f"{self.prefix}/availability", "offline", retain=True, force=True)
                time.sleep(0.05)
            finally:
                self.capture.close()
                client.loop_stop()
                client.disconnect()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Hisense H-NET to MQTT decoder/controller")
    p.add_argument("-c", "--config", default="config.yml")
    p.add_argument("--broker")
    p.add_argument("--port", type=int)
    p.add_argument("--remote-system-src", help="Override virtual Hi-Mit system source, e.g. 0x29 or 0x31")
    p.add_argument("--system-controller-src", help="Override learned System Controller source")
    p.add_argument("--passive-seconds", type=float)
    p.add_argument("--no-active-probe", action="store_true")
    p.add_argument("--no-virtual-remote", action="store_true", help="Allow active status probes but never take over the Hi-Mit role")
    p.add_argument("--force-virtual-remote", action="store_true", help="Force virtual Hi-Mit takeover immediately (use only with physical Hi-Mit disconnected)")
    p.add_argument("--dry-run", action="store_true", help="Decode/publish but do not write to P1P2/W")
    p.add_argument("--log-level")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    try:
        cfg = load_yaml(args.config)
        cfg["_config_dir"] = str(Path(args.config).resolve().parent)
    except Exception as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    level = args.log_level or cfg.get("logging", {}).get("level", "INFO")
    logging.basicConfig(
        level=getattr(logging, str(level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    engine = ProtocolEngine(cfg, args)

    def stop(signum: int, frame: Any) -> None:
        engine.running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    engine.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
