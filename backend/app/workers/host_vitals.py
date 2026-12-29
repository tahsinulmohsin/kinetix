from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from typing import Any, Optional

from ..db import get_db
from .alerts import alert_manager

logger = logging.getLogger("netmon.host")

_latest_vitals: dict[str, Any] = {}
_prev_cpu_stat: Optional[tuple[int, int]] = None
_last_disk_alert_ts: float = 0.0
_last_temp_alert_ts: float = 0.0
_prev_ac_online: Optional[bool] = None


def get_host_vitals() -> dict[str, Any]:
    return dict(_latest_vitals) if _latest_vitals else _read_vitals_once()


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _read_cpu_pct() -> Optional[float]:
    global _prev_cpu_stat
    line = ""
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            line = f.readline().strip()
    except Exception:
        return None
    if not line.startswith("cpu "):
        return None
    parts = [int(x) for x in line.split()[1:] if x.isdigit()]
    if len(parts) < 4:
        return None
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    total = sum(parts)
    pct: Optional[float] = None
    if _prev_cpu_stat is not None:
        p_total, p_idle = _prev_cpu_stat
        dt = total - p_total
        di = idle - p_idle
        if dt > 0:
            pct = round(max(0.0, min(100.0, (1.0 - di / dt) * 100.0)), 1)
    _prev_cpu_stat = (total, idle)
    return pct


def _read_mem() -> dict[str, float]:
    total_kb = 0
    avail_kb = 0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    total_kb = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    avail_kb = int(line.split()[1])
    except Exception:
        return {"mem_total_gb": 0.0, "mem_used_gb": 0.0, "mem_pct": 0.0}
    if total_kb <= 0:
        return {"mem_total_gb": 0.0, "mem_used_gb": 0.0, "mem_pct": 0.0}
    used_kb = max(0, total_kb - avail_kb)
    return {
        "mem_total_gb": round(total_kb / (1024 * 1024), 1),
        "mem_used_gb": round(used_kb / (1024 * 1024), 1),
        "mem_pct": round((used_kb / total_kb) * 100.0, 1),
    }


def _read_disk() -> dict[str, float]:
    target = "/app/data" if os.path.exists("/app/data") else "/"
    try:
        du = shutil.disk_usage(target)
        total_gb = du.total / (1024 ** 3)
        used_gb = du.used / (1024 ** 3)
        free_gb = du.free / (1024 ** 3)
        pct = (du.used / du.total * 100.0) if du.total > 0 else 0.0
        return {
            "disk_total_gb": round(total_gb, 1),
            "disk_used_gb": round(used_gb, 1),
            "disk_free_gb": round(free_gb, 1),
            "disk_pct": round(pct, 1),
        }
    except Exception:
        return {"disk_total_gb": 0.0, "disk_used_gb": 0.0, "disk_free_gb": 0.0, "disk_pct": 0.0}


def _read_thermals() -> tuple[Optional[float], list[dict[str, Any]]]:
    base = "/sys/class/thermal"
    zones: list[dict[str, Any]] = []
    pkg_temp: Optional[float] = None
    if not os.path.isdir(base):
        return None, zones
    for name in sorted(os.listdir(base)):
        if not name.startswith("thermal_zone"):
            continue
        zpath = os.path.join(base, name)
        ztype = _read_text(os.path.join(zpath, "type")) or name
        raw_t = _read_text(os.path.join(zpath, "temp"))
        try:
            temp_c = round(int(raw_t) / 1000.0, 1)
        except Exception:
            continue
        if temp_c <= 0 or temp_c > 150:
            continue
        zones.append({"name": ztype, "temp_c": temp_c})
        if ztype == "x86_pkg_temp":
            pkg_temp = temp_c
    if pkg_temp is None and zones:
        pkg_temp = max(z["temp_c"] for z in zones)
    return pkg_temp, zones


def _read_power() -> dict[str, Any]:
    base = "/sys/class/power_supply"
    ac_online: Optional[bool] = None
    has_battery = False
    battery_pct: Optional[int] = None
    battery_status = ""
    if os.path.isdir(base):
        for name in sorted(os.listdir(base)):
            ppath = os.path.join(base, name)
            ptype = _read_text(os.path.join(ppath, "type")).lower()
            if ptype == "mains":
                online = _read_text(os.path.join(ppath, "online"))
                if online in ("0", "1"):
                    ac_online = online == "1"
            elif ptype == "battery":
                has_battery = True
                cap = _read_text(os.path.join(ppath, "capacity"))
                if cap.isdigit():
                    battery_pct = int(cap)
                battery_status = _read_text(os.path.join(ppath, "status"))
    return {
        "ac_online": ac_online,
        "has_battery": has_battery,
        "battery_pct": battery_pct,
        "battery_status": battery_status,
    }


def _read_uptime_sec() -> int:
    raw = _read_text("/proc/uptime")
    if raw:
        try:
            return int(float(raw.split()[0]))
        except Exception:
            pass
    return 0


def _read_loadavg() -> list[float]:
    raw = _read_text("/proc/loadavg")
    if raw:
        try:
            parts = raw.split()[:3]
            return [round(float(x), 2) for x in parts]
        except Exception:
            pass
    return [0.0, 0.0, 0.0]


def _read_vitals_once() -> dict[str, Any]:
    cpu_pct = _read_cpu_pct()
    mem = _read_mem()
    disk = _read_disk()
    cpu_temp_c, zones = _read_thermals()
    power = _read_power()
    return {
        "ts": int(time.time()),
        "cpu_pct": cpu_pct if cpu_pct is not None else 0.0,
        "cpu_cores": os.cpu_count() or 1,
        "loadavg": _read_loadavg(),
        "uptime_sec": _read_uptime_sec(),
        "cpu_temp_c": cpu_temp_c,
        "zones": zones,
        **mem,
        **disk,
        **power,
    }


async def _check_alerts(vitals: dict[str, Any]) -> None:
    global _last_disk_alert_ts, _last_temp_alert_ts, _prev_ac_online
    now_mono = time.monotonic()
    db = await get_db()

    # Disk space alert (60 min cooldown)
    disk_pct = float(vitals.get("disk_pct") or 0.0)
    if disk_pct >= 85.0 and (now_mono - _last_disk_alert_ts) >= 3600:
        _last_disk_alert_ts = now_mono
        sev = "critical" if disk_pct >= 92.0 else "warning"
        await alert_manager.emit_event(
            db,
            severity=sev,
            source="host:disk",
            title=f"Server disk usage at {disk_pct:.1f}%",
            detail=f"{vitals.get('disk_free_gb')} GB free of {vitals.get('disk_total_gb')} GB on /DATA.",
        )

    # CPU temperature alert (30 min cooldown)
    temp_c = vitals.get("cpu_temp_c")
    if temp_c is not None and temp_c >= 85.0 and (now_mono - _last_temp_alert_ts) >= 1800:
        _last_temp_alert_ts = now_mono
        sev = "critical" if temp_c >= 93.0 else "warning"
        await alert_manager.emit_event(
            db,
            severity=sev,
            source="host:thermal",
            title=f"High CPU temperature ({temp_c:.0f}°C)",
            detail="Check HP 250 G4 cooling fan, vents, and ambient temperature.",
        )

    # AC power state transition alert
    ac = vitals.get("ac_online")
    has_bat = vitals.get("has_battery")
    if has_bat and ac is not None:
        if _prev_ac_online is True and ac is False:
            bat = vitals.get("battery_pct")
            await alert_manager.emit_event(
                db,
                severity="critical",
                source="host:power",
                title="AC power disconnected",
                detail=f"Server is running on battery ({bat}% remaining)." if bat is not None else "Server is running on battery.",
            )
        elif _prev_ac_online is False and ac is True:
            await alert_manager.emit_event(
                db,
                severity="info",
                source="host:power",
                title="AC power restored",
                detail="Server is back on mains power.",
            )
        _prev_ac_online = ac


async def host_vitals_loop() -> None:
    global _latest_vitals
    # Warm CPU counter baseline
    _read_cpu_pct()
    await asyncio.sleep(1)
    while True:
        try:
            vitals = _read_vitals_once()
            _latest_vitals = vitals
            await _check_alerts(vitals)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Host vitals loop error: %s", exc)
        await asyncio.sleep(15)
