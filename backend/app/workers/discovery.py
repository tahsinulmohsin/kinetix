from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from typing import Optional

import aiosqlite

from ..config import settings
from ..db import get_db, get_setting
from .alerts import alert_manager

logger = logging.getLogger("netmon.discovery")

# Compact common OUI vendor prefix table (covers typical home LAN gear)
OUI_VENDORS = {
    "00:1a:11": "Google",
    "1c:53:f9": "Google",
    "3c:5a:b4": "Google",
    "f4:f5:d8": "Google",
    "64:64:4a": "Xiaomi",
    "28:6c:07": "Xiaomi",
    "50:64:2b": "Xiaomi",
    "68:ab:bc": "Xiaomi",
    "9c:30:5b": "Hon Hai / Foxconn",
    "a0:a3:f0": "Espressif",
    "24:6f:28": "Espressif",
    "30:ae:a4": "Espressif",
    "c4:4f:33": "Espressif",
    "c0:c7:db": "TP-Link",
    "50:c7:bf": "TP-Link",
    "b0:be:76": "TP-Link",
    "ac:84:c6": "TP-Link",
    "6c:4b:90": "LiteON / HP",
    "dc:a6:32": "Raspberry Pi",
    "b8:27:eb": "Raspberry Pi",
    "e4:5f:01": "Raspberry Pi",
    "2c:cf:67": "Raspberry Pi",
    "00:17:88": "Philips Hue",
    "f0:18:98": "Apple",
    "a4:83:e7": "Apple",
    "3c:22:fb": "Apple",
    "bc:d0:74": "Apple",
    "ac:de:48": "Apple",
    "00:e0:4c": "Realtek",
    "10:7b:44": "ASUSTeK",
    "04:d9:f5": "ASUSTeK",
    "70:85:c2": "ASRock",
    "d8:bb:c1": "Micro-Star",
    "30:9c:23": "Micro-Star",
    "00:15:5d": "Microsoft Hyper-V",
    "bc:24:11": "Proxmox",
    "02:42:ac": "Docker",
    "18:fe:34": "Espressif",
    "6c:c3:6a": "TP-Link / Tuya",
    "00:1e:c2": "Apple",
    "08:00:27": "Oracle VirtualBox",
}

_baseline_completed = False
_scan_lock = asyncio.Lock()


def lookup_vendor(mac: str) -> str:
    if not mac:
        return ""
    norm = mac.lower().strip()
    prefix = ":".join(norm.split(":")[:3])
    if prefix in OUI_VENDORS:
        return OUI_VENDORS[prefix]
    try:
        first_octet = int(norm.split(":")[0], 16)
        if first_octet & 0x02:
            return "Randomized MAC"
    except Exception:
        pass
    return ""


async def _run_cmd(args: list[str], timeout: float = 25.0) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return stdout.decode("utf-8", errors="ignore")
    except Exception:
        return ""


async def _rdns(ip: str, sem: asyncio.Semaphore) -> str:
    loop = asyncio.get_running_loop()
    async with sem:
        try:
            res = await asyncio.wait_for(loop.run_in_executor(None, socket.gethostbyaddr, ip), timeout=1.5)
            return res[0].rstrip(".") if res and res[0] else ""
        except Exception:
            return ""


def _read_self_device(iface: str) -> Optional[dict[str, str]]:
    mac = ""
    try:
        with open(f"/sys/class/net/{iface}/address", "r", encoding="utf-8") as f:
            mac = f.read().strip().lower()
    except Exception:
        pass
    ip = ""
    try:
        import subprocess

        out = subprocess.check_output(
            ["ip", "-4", "-brief", "addr", "show", "dev", iface],
            text=True,
            timeout=3,
        )
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)/\d+", out)
        if m:
            ip = m.group(1)
    except Exception:
        pass
    if not ip:
        return None
    return {
        "ip": ip,
        "mac": mac,
        "vendor": lookup_vendor(mac) or "Host Server",
        "hostname": socket.gethostname(),
    }


async def run_discovery_scan(db: aiosqlite.Connection) -> dict:
    global _baseline_completed
    if _scan_lock.locked():
        return {"status": "already_running", "discovered": 0, "new_devices": 0}

    async with _scan_lock:
        iface = settings.lan_interface
        found: dict[str, dict[str, str]] = {}

        # 1. Active ARP scan
        arp_out = await _run_cmd(
            ["arp-scan", f"--interface={iface}", "--localnet", "--plain", "--ignoredups", "--retry=2"],
            timeout=30.0,
        )
        for line in arp_out.splitlines():
            parts = line.strip().split("\t")
            if len(parts) >= 2 and re.match(r"^\d+\.\d+\.\d+\.\d+$", parts[0]):
                ip, mac = parts[0], parts[1].lower()
                vendor = parts[2].strip() if len(parts) >= 3 else ""
                if not vendor or vendor.lower().startswith("(unknown"):
                    vendor = lookup_vendor(mac)
                found[ip] = {"ip": ip, "mac": mac, "vendor": vendor}

        # 2. Merge kernel ARP/neighbor cache
        neigh_out = await _run_cmd(["ip", "-4", "neigh", "show", "dev", iface], timeout=5.0)
        for line in neigh_out.splitlines():
            m = re.match(r"^(\d+\.\d+\.\d+\.\d+)\s+.*lladdr\s+([0-9a-fA-F:]{17})\s+(\S+)", line.strip())
            if m:
                ip, mac, state = m.group(1), m.group(2).lower(), m.group(3).upper()
                if state in ("FAILED", "INCOMPLETE"):
                    continue
                if ip not in found:
                    found[ip] = {"ip": ip, "mac": mac, "vendor": lookup_vendor(mac)}
                elif not found[ip].get("mac"):
                    found[ip]["mac"] = mac

        # 3. Ensure local host itself is included
        self_dev = _read_self_device(iface)
        if self_dev:
            existing = found.get(self_dev["ip"], {})
            found[self_dev["ip"]] = {
                "ip": self_dev["ip"],
                "mac": self_dev["mac"] or existing.get("mac", ""),
                "vendor": existing.get("vendor") or self_dev["vendor"],
                "hostname": self_dev["hostname"],
            }

        # 4. Bounded reverse DNS lookups
        sem = asyncio.Semaphore(10)
        ips_to_resolve = [ip for ip, d in found.items() if not d.get("hostname")]
        if ips_to_resolve:
            rdns_results = await asyncio.gather(*[_rdns(ip, sem) for ip in ips_to_resolve])
            for ip, host in zip(ips_to_resolve, rdns_results):
                if host:
                    found[ip]["hostname"] = host

        now = int(time.time())
        new_count = 0
        gw_ip = await get_setting(db, "gateway_ip", settings.gateway_ip)
        self_ip = self_dev["ip"] if self_dev else ""

        async with db.execute("SELECT id, ip, mac, hostname, vendor, is_known, missed_scans FROM devices") as cur:
            existing_rows = {r["ip"]: dict(r) for r in await cur.fetchall()}

        for ip, info in found.items():
            mac = info.get("mac", "")
            vendor = info.get("vendor", "") or lookup_vendor(mac)
            hostname = info.get("hostname", "")
            if ip in existing_rows:
                ex = existing_rows[ip]
                await db.execute(
                    """
                    UPDATE devices
                    SET mac = CASE WHEN ? != '' THEN ? ELSE mac END,
                        vendor = CASE WHEN ? != '' THEN ? ELSE vendor END,
                        hostname = CASE WHEN ? != '' THEN ? ELSE hostname END,
                        is_online = 1,
                        missed_scans = 0,
                        last_seen = ?
                    WHERE ip = ?
                    """,
                    (mac, mac, vendor, vendor, hostname, hostname, now, ip),
                )
            else:
                tag = "Servers" if ip == self_ip else ("Infrastructure" if ip == gw_ip else "Unknown")
                icon = "server" if ip == self_ip else ("router" if ip == gw_ip else "device")
                custom_name = "Homelab Server" if ip == self_ip else ("LAN Gateway" if ip == gw_ip else "")
                is_known = 1 if (not _baseline_completed or ip in (self_ip, gw_ip)) else 0
                await db.execute(
                    """
                    INSERT INTO devices (
                        ip, mac, hostname, vendor, custom_name, icon, tag,
                        is_known, is_online, missed_scans, first_seen, last_seen
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
                    """,
                    (ip, mac, hostname, vendor, custom_name, icon, tag, is_known, now, now),
                )
                if _baseline_completed and not is_known:
                    new_count += 1
                    label = hostname or vendor or ip
                    await alert_manager.emit_event(
                        db,
                        severity="warning",
                        source=f"device:{ip}",
                        title=f"New device joined: {label}",
                        detail=f"IP {ip}" + (f" · MAC {mac}" if mac else "") + (f" · {vendor}" if vendor else ""),
                    )

        # Mark absent devices offline after > 2 missed scans
        for ip, ex in existing_rows.items():
            if ip not in found:
                missed = int(ex.get("missed_scans") or 0) + 1
                is_online = 0 if missed >= 2 else 1
                await db.execute(
                    "UPDATE devices SET missed_scans = ?, is_online = ? WHERE ip = ?",
                    (missed, is_online, ip),
                )

        await db.commit()
        _baseline_completed = True
        logger.info("Discovery scan complete: %d active, %d new", len(found), new_count)
        return {"status": "ok", "discovered": len(found), "new_devices": new_count}


async def discovery_loop() -> None:
    await asyncio.sleep(2)
    while True:
        try:
            db = await get_db()
            await run_discovery_scan(db)
            try:
                interval = max(120, int(await get_setting(db, "discovery_interval_sec", str(settings.discovery_interval_sec))))
            except ValueError:
                interval = settings.discovery_interval_sec
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Discovery loop error: %s", exc)
            interval = 300
        await asyncio.sleep(interval)
