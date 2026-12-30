from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import get_current_user
from ..config import settings
from ..db import get_db, get_setting
from ..workers.adguard import (
    clear_adguard_dns_cache,
    get_adguard_client_policy,
    is_protected_homelab_ip,
    set_adguard_client_blocked_services,
)
from ..workers.alerts import alert_manager
from ..workers.bandwidth import (
    bandwidth_monitor,
    set_device_internet_access,
    sync_router_names_now,
)
from ..workers.discovery import run_discovery_scan

router = APIRouter(prefix="/api/devices", tags=["devices"])


class DeviceUpdateBody(BaseModel):
    custom_name: Optional[str] = None
    icon: Optional[str] = None
    tag: Optional[str] = None
    static_ip_label: Optional[str] = None
    is_known: Optional[bool] = None


class DeviceInternetBody(BaseModel):
    paused: bool


class DeviceBlockedServicesBody(BaseModel):
    services: list[str]


@router.get("")
async def list_devices(_: dict = Depends(get_current_user)):
    db = await get_db()
    meta_by_mac = bandwidth_monitor.get_router_device_meta()
    bypass_by_mac = bandwidth_monitor.get_dns_bypass_map()
    meta_by_ip = {v["ip"]: (k, v) for k, v in meta_by_mac.items() if v.get("ip")}

    async with db.execute(
        """
        SELECT d.*,
               (SELECT COALESCE(SUM(hits), 0) FROM activity_log a WHERE a.client_ip = d.ip AND a.ts >= strftime('%s','now') - 3600) AS queries_1h
        FROM devices d
        ORDER BY d.is_online DESC, d.is_known ASC, d.last_seen DESC
        """
    ) as cur:
        rows = []
        for r in await cur.fetchall():
            d = dict(r)
            mac_l = (d.get("mac") or "").lower().strip()
            meta = meta_by_mac.get(mac_l)
            if not meta and d.get("ip") in meta_by_ip:
                mac_l, meta = meta_by_ip[d["ip"]]
            bypass = bypass_by_mac.get(mac_l)
            d["conn_type"] = meta.get("conn_type", "") if meta else ""
            d["signal"] = meta.get("signal") if meta else None
            d["wan_allowed"] = bool(meta.get("wan_allowed", True)) if meta else True
            d["dns_bypass"] = bool(bypass)
            d["dns_bypass_reason"] = bypass.get("reason", "") if bypass else ""
            rows.append(d)
    return {"devices": rows}


@router.post("/scan")
async def trigger_scan(_: dict = Depends(get_current_user)):
    db = await get_db()
    result = await run_discovery_scan(db)
    return result


@router.post("/sync-router-names")
async def sync_router_names(_: dict = Depends(get_current_user)):
    result = await sync_router_names_now()
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message") or "Router sync failed")
    return result


@router.get("/{device_id}")
async def get_device(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT * FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    dev = dict(row)
    async with db.execute(
        """
        SELECT id, ts, domain, service_name, category, status, hits
        FROM activity_log
        WHERE client_ip = ?
        ORDER BY ts DESC
        LIMIT 25
        """,
        (dev["ip"],),
    ) as cur:
        recent_activity = [dict(r) for r in await cur.fetchall()]
    return {"device": dev, "recent_activity": recent_activity}


@router.patch("/{device_id}")
async def update_device(device_id: int, body: DeviceUpdateBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT id FROM devices WHERE id = ?", (device_id,)) as cur:
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="Device not found")

    fields: list[str] = []
    values: list = []
    if body.custom_name is not None:
        fields.append("custom_name = ?")
        values.append(body.custom_name.strip()[:80])
    if body.icon is not None:
        fields.append("icon = ?")
        values.append(body.icon.strip()[:32])
    if body.tag is not None:
        fields.append("tag = ?")
        values.append(body.tag.strip()[:32])
    if body.static_ip_label is not None:
        fields.append("static_ip_label = ?")
        values.append(body.static_ip_label.strip()[:64])
    if body.is_known is not None:
        fields.append("is_known = ?")
        values.append(1 if body.is_known else 0)

    if fields:
        values.append(device_id)
        await db.execute(f"UPDATE devices SET {', '.join(fields)} WHERE id = ?", values)
        await db.commit()

    async with db.execute("SELECT * FROM devices WHERE id = ?", (device_id,)) as cur:
        updated = dict(await cur.fetchone())
    return {"device": updated}


@router.delete("/{device_id}")
async def delete_device(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    await db.commit()
    return {"ok": True}


@router.post("/{device_id}/ping")
async def device_ping(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT ip FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = row["ip"]
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid device IP address")

    proc = await asyncio.create_subprocess_exec(
        "ping",
        "-c",
        "5",
        "-i",
        "0.25",
        "-W",
        "1",
        ip,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=12.0)
    out = stdout.decode("utf-8", errors="ignore")
    rtts = [float(m.group(1)) for m in re.finditer(r"time=([\d.]+)\s*ms", out)]
    loss_m = re.search(r"(\d+(?:\.\d+)?)%\s+packet\s+loss", out)
    stats_m = re.search(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms", out)

    return {
        "ip": ip,
        "sent": 5,
        "received": len(rtts),
        "packet_loss_pct": float(loss_m.group(1)) if loss_m else 100.0,
        "rtts_ms": rtts,
        "min_ms": float(stats_m.group(1)) if stats_m else None,
        "avg_ms": float(stats_m.group(2)) if stats_m else None,
        "max_ms": float(stats_m.group(3)) if stats_m else None,
        "jitter_ms": float(stats_m.group(4)) if stats_m else None,
        "raw": out.strip() or stderr.decode("utf-8", errors="ignore").strip(),
    }


@router.post("/{device_id}/rdns")
async def device_rdns(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT ip, hostname FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = row["ip"]
    loop = asyncio.get_running_loop()
    ptr = ""
    aliases: list[str] = []
    forward_ips: list[str] = []
    error = ""
    try:
        res = await asyncio.wait_for(loop.run_in_executor(None, socket.gethostbyaddr, ip), timeout=4.0)
        ptr = res[0].rstrip(".")
        aliases = list(res[1])
        await db.execute("UPDATE devices SET hostname = ? WHERE id = ?", (ptr, device_id))
        await db.commit()
        try:
            fwd = await asyncio.wait_for(loop.run_in_executor(None, socket.getaddrinfo, ptr, None), timeout=3.0)
            forward_ips = sorted({item[4][0] for item in fwd})
        except Exception:
            pass
    except Exception as exc:
        error = str(exc) or "No PTR record found"

    return {"ip": ip, "hostname": ptr, "aliases": aliases, "forward_ips": forward_ips, "error": error}


@router.post("/{device_id}/wol")
async def device_wol(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT ip, mac, custom_name, hostname FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    mac = (row["mac"] or "").strip()
    clean = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(clean) != 12:
        raise HTTPException(status_code=400, detail="Valid MAC address is required for Wake-on-LAN")

    magic = b"\xff" * 6 + bytes.fromhex(clean) * 16
    broadcast_targets = ["255.255.255.255"]
    try:
        net = ipaddress.ip_network(settings.lan_subnet, strict=False)
        broadcast_targets.insert(0, str(net.broadcast_address))
    except Exception:
        pass

    sent_to: list[str] = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        for bcast in broadcast_targets:
            sock.sendto(magic, (bcast, 9))
            sent_to.append(f"{bcast}:9")
    finally:
        sock.close()

    return {
        "ok": True,
        "mac": mac,
        "sent_to": sent_to,
        "message": f"Magic packet sent to {mac}",
    }


@router.get("/{device_id}/timeline24h")
async def device_timeline_24h(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT ip, mac FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = row["ip"] or ""
    mac_l = (row["mac"] or "").lower().strip()

    now = int(time.time())
    cur_hour = (now // 3600) * 3600
    start_hour = cur_hour - 23 * 3600

    bw_by_hour: dict[int, tuple[int, int]] = {}
    if mac_l or ip:
        async with db.execute(
            """
            SELECT hour_ts, COALESCE(SUM(down_bytes), 0) AS d, COALESCE(SUM(up_bytes), 0) AS u
            FROM device_bandwidth_hourly
            WHERE hour_ts >= ? AND (LOWER(mac) = ? OR (ip != '' AND ip = ?))
            GROUP BY hour_ts
            """,
            (start_hour, mac_l, ip),
        ) as cur:
            for r in await cur.fetchall():
                bw_by_hour[int(r["hour_ts"])] = (int(r["d"]), int(r["u"]))

    svc_by_hour: dict[int, dict[str, int]] = {}
    if ip:
        async with db.execute(
            """
            SELECT (ts / 3600) * 3600 AS hts, service_name, COALESCE(SUM(hits), 0) AS hits
            FROM activity_log
            WHERE client_ip = ? AND ts >= ? AND status = 'allowed'
            GROUP BY hts, service_name
            """,
            (ip, start_hour),
        ) as cur:
            for r in await cur.fetchall():
                hts = int(r["hts"])
                m = svc_by_hour.setdefault(hts, {})
                sname = str(r["service_name"] or "")
                if sname:
                    m[sname] = m.get(sname, 0) + int(r["hits"])

    hours = []
    for i in range(24):
        hts = start_hour + i * 3600
        d_b, u_b = bw_by_hour.get(hts, (0, 0))
        sm = svc_by_hour.get(hts, {})
        top_svcs = [
            {"service_name": k, "hits": v}
            for k, v in sorted(sm.items(), key=lambda x: x[1], reverse=True)[:4]
        ]
        hours.append(
            {
                "hour_ts": hts,
                "down_bytes": d_b,
                "up_bytes": u_b,
                "total_bytes": d_b + u_b,
                "top_services": top_svcs,
            }
        )
    return {"hours": hours}


@router.get("/{device_id}/controls")
async def device_controls(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT ip, mac FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = (row["ip"] or "").strip()
    mac_l = (row["mac"] or "").lower().strip()
    meta_map = bandwidth_monitor.get_router_device_meta()
    caps = bandwidth_monitor.get_router_capabilities()
    pause_supported = bool(caps.get("device_pause", False))
    meta = meta_map.get(mac_l) or {}
    wan_allowed = bool(meta.get("wan_allowed", True))
    extra_csv = await get_setting(db, "homelab_exempt_ips", "")
    protected = is_protected_homelab_ip(ip, extra_csv)
    has_mac = len(re.sub(r"[^0-9a-fA-F]", "", mac_l)) == 12
    ag = await get_adguard_client_policy(ip) if ip else {
        "blocked_services": [],
        "parental_enabled": False,
        "safe_search_enabled": False,
        "adguard_connected": False,
    }
    return {
        "wan_allowed": wan_allowed,
        "can_pause": has_mac and not protected and pause_supported,
        "pause_supported": pause_supported,
        "protected": protected,
        "blocked_services": ag.get("blocked_services", []),
        "parental_enabled": bool(ag.get("parental_enabled", False)),
        "safe_search_enabled": bool(ag.get("safe_search_enabled", False)),
        "adguard_connected": bool(ag.get("adguard_connected", False)),
    }


@router.post("/{device_id}/internet")
async def device_set_internet(device_id: int, body: DeviceInternetBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT ip, mac, custom_name, hostname FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = (row["ip"] or "").strip()
    mac = (row["mac"] or "").strip()
    extra_csv = await get_setting(db, "homelab_exempt_ips", "")
    if is_protected_homelab_ip(ip, extra_csv):
        raise HTTPException(status_code=400, detail="Cannot pause the gateway or homelab server")
    if len(re.sub(r"[^0-9a-fA-F]", "", mac)) != 12:
        raise HTTPException(status_code=400, detail="Valid MAC address is required")
    res = await set_device_internet_access(mac, paused=body.paused)
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("message") or "Router refused change")
    label = row["custom_name"] or row["hostname"] or ip or mac
    await alert_manager.emit_event(
        db,
        severity="info",
        source=f"control:{mac.lower()}",
        title=f"{'Paused' if body.paused else 'Resumed'} internet for {label}",
        detail=f"Updated router internet filter for {mac.upper()}.",
    )
    return res


@router.post("/{device_id}/blocked-services")
async def device_set_blocked_services(
    device_id: int,
    body: DeviceBlockedServicesBody,
    _: dict = Depends(get_current_user),
):
    db = await get_db()
    async with db.execute("SELECT ip, mac, custom_name, hostname FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = (row["ip"] or "").strip()
    mac = (row["mac"] or "").strip()
    if not ip:
        raise HTTPException(status_code=400, detail="Device IP is required")
    extra_csv = await get_setting(db, "homelab_exempt_ips", "")
    if is_protected_homelab_ip(ip, extra_csv):
        raise HTTPException(status_code=400, detail="Cannot block services on the homelab server, Docker network, or gateway.")
    label = row["custom_name"] or row["hostname"] or ip
    res = await set_adguard_client_blocked_services(ip, label, body.services, mac=mac)
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("message") or "AdGuard update failed")
    await clear_adguard_dns_cache()
    await alert_manager.emit_event(
        db,
        severity="info",
        source=f"adguard:client:{ip}",
        title=f"Updated blocked services for {label}",
        detail=f"{len(res.get('blocked_services', []))} service(s) blocked on {ip}.",
    )
    return res
