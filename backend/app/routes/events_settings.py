from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..auth import extract_session_from_ws, get_current_user
from ..db import get_all_settings, get_db, set_setting
from ..workers.adguard import get_adguard_status, invalidate_rules_cache, test_adguard_connection
from ..workers.bandwidth import bandwidth_monitor, invalidate_router_session, test_router_connection
from ..workers.routers import PROVIDER_CATALOG, ROUTER_PROVIDERS
from ..workers.speedtest import get_speedtest_status, poll_speedtest_once
from ..ws_manager import hub

router = APIRouter(tags=["events-settings"])


class SettingsUpdateBody(BaseModel):
    adguard_url: Optional[str] = None
    adguard_user: Optional[str] = None
    adguard_pass: Optional[str] = None
    router_provider: Optional[str] = None
    router_url: Optional[str] = None
    router_username: Optional[str] = None
    router_password: Optional[str] = None
    router_wan_iface: Optional[str] = None
    router_snmp_community: Optional[str] = None
    wan_capacity_mbps: Optional[int] = None
    speedtest_url: Optional[str] = None
    speedtest_token: Optional[str] = None
    daily_device_quota_gb: Optional[float] = None
    sustained_speed_mbps: Optional[float] = None
    sustained_speed_minutes: Optional[int] = None
    alert_failure_threshold: Optional[int] = None
    discovery_interval_sec: Optional[int] = None
    ping_interval_sec: Optional[int] = None
    metrics_retention_days: Optional[int] = None


class BackupImportBody(BaseModel):
    format: str
    devices: list[dict[str, Any]] = []
    service_rules: list[dict[str, Any]] = []
    ping_targets: list[dict[str, Any]] = []
    settings: dict[str, Any] = {}


NON_SECRET_SETTING_KEYS = {
    "adguard_url",
    "router_provider",
    "router_url",
    "router_username",
    "router_wan_iface",
    "wan_capacity_mbps",
    "speedtest_url",
    "daily_device_quota_gb",
    "sustained_speed_mbps",
    "sustained_speed_minutes",
    "block_page_title",
    "block_page_message",
    "block_page_footer",
    "block_page_accent",
    "block_page_show_domain",
    "block_page_ip",
    "alert_failure_threshold",
    "discovery_interval_sec",
    "ping_interval_sec",
    "metrics_retention_days",
}


class AdGuardTestBody(BaseModel):
    url: str
    user: str = ""
    password: str = ""


class RouterTestBody(BaseModel):
    provider: Optional[str] = None
    url: str = ""
    username: str = ""
    password: str = ""
    wan_iface: str = ""
    snmp_community: str = ""


class PingTargetBody(BaseModel):
    name: str
    target: str
    probe_type: str = "icmp"
    role: str = "service"
    enabled: bool = True


@router.get("/api/events")
async def list_events(
    include_dismissed: bool = Query(False),
    severity: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=300),
    _: dict = Depends(get_current_user),
):
    db = await get_db()
    clauses: list[str] = []
    params: list = []
    if not include_dismissed:
        clauses.append("dismissed = 0")
    if severity and severity != "all":
        clauses.append("severity = ?")
        params.append(severity)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    async with db.execute(f"SELECT * FROM events {where_sql} ORDER BY ts DESC, id DESC LIMIT ?", params) as cur:
        items = [dict(r) for r in await cur.fetchall()]
    async with db.execute("SELECT COUNT(*) AS c FROM events WHERE acknowledged = 0 AND dismissed = 0") as cur:
        unread = (await cur.fetchone())["c"]
    return {"events": items, "unread_count": int(unread or 0)}


@router.post("/api/events/{event_id}/ack")
async def ack_event(event_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute("UPDATE events SET acknowledged = 1 WHERE id = ?", (event_id,))
    await db.commit()
    return {"ok": True}


@router.post("/api/events/{event_id}/dismiss")
async def dismiss_event(event_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute("UPDATE events SET dismissed = 1, acknowledged = 1 WHERE id = ?", (event_id,))
    await db.commit()
    return {"ok": True}


@router.post("/api/events/ack-all")
async def ack_all_events(_: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute("UPDATE events SET acknowledged = 1 WHERE dismissed = 0")
    await db.commit()
    return {"ok": True}


@router.get("/api/settings")
async def read_settings(_: dict = Depends(get_current_user)):
    db = await get_db()
    raw = await get_all_settings(db)
    # Mask stored password while indicating whether one is saved
    has_pass = bool(raw.get("adguard_pass"))
    has_router_pass = bool(raw.get("router_password"))
    has_router_community = bool(raw.get("router_snmp_community"))
    has_st_token = bool(raw.get("speedtest_token"))
    safe = {
        **raw,
        "adguard_pass": "",
        "adguard_has_pass": has_pass,
        "router_password": "",
        "router_has_pass": has_router_pass,
        "router_snmp_community": "",
        "router_has_community": has_router_community,
        "speedtest_token": "",
        "speedtest_has_token": has_st_token,
    }
    since_7d = int(time.time()) - 604800
    async with db.execute(
        """
        SELECT t.*,
               u.total_cnt AS samples_7d,
               u.up_cnt AS up_7d
        FROM ping_targets t
        LEFT JOIN (
            SELECT target_id, COUNT(*) AS total_cnt, SUM(CASE WHEN is_up = 1 THEN 1 ELSE 0 END) AS up_cnt
            FROM telemetry_samples
            WHERE ts >= ?
            GROUP BY target_id
        ) u ON u.target_id = t.id
        ORDER BY t.id ASC
        """,
        (since_7d,),
    ) as cur:
        targets = []
        for r in await cur.fetchall():
            d = dict(r)
            tot = int(d.pop("samples_7d", 0) or 0)
            up_c = int(d.pop("up_7d", 0) or 0)
            d["samples_7d"] = tot
            d["uptime_7d_pct"] = round((up_c / tot) * 100.0, 2) if tot > 0 else None
            targets.append(d)
    return {
        "settings": safe,
        "adguard_status": get_adguard_status(),
        "router_status": bandwidth_monitor.get_router_status(),
        "router_providers": PROVIDER_CATALOG,
        "speedtest_status": get_speedtest_status(),
        "ping_targets": targets,
    }


@router.put("/api/settings")
async def write_settings(body: SettingsUpdateBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    if body.adguard_url is not None:
        await set_setting(db, "adguard_url", body.adguard_url.strip().rstrip("/"))
    if body.adguard_user is not None:
        await set_setting(db, "adguard_user", body.adguard_user.strip())
    if body.adguard_pass is not None and body.adguard_pass != "":
        await set_setting(db, "adguard_pass", body.adguard_pass)
    router_changed = False
    if body.router_provider is not None:
        pid = body.router_provider.strip().lower()
        if pid not in ROUTER_PROVIDERS:
            raise HTTPException(status_code=400, detail=f"Unsupported router provider: {pid}")
        await set_setting(db, "router_provider", pid)
        router_changed = True
    if body.router_url is not None:
        await set_setting(db, "router_url", body.router_url.strip().rstrip("/"))
        router_changed = True
    if body.router_username is not None:
        await set_setting(db, "router_username", body.router_username.strip())
        router_changed = True
    if body.router_password is not None and body.router_password != "":
        await set_setting(db, "router_password", body.router_password)
        router_changed = True
    if body.router_wan_iface is not None:
        await set_setting(db, "router_wan_iface", body.router_wan_iface.strip())
        router_changed = True
    if body.router_snmp_community is not None and body.router_snmp_community != "":
        await set_setting(db, "router_snmp_community", body.router_snmp_community.strip())
        router_changed = True
    if body.wan_capacity_mbps is not None:
        await set_setting(db, "wan_capacity_mbps", str(max(1, min(10000, body.wan_capacity_mbps))))
    if body.speedtest_url is not None:
        await set_setting(db, "speedtest_url", body.speedtest_url.strip().rstrip("/"))
    if body.speedtest_token is not None and body.speedtest_token != "":
        await set_setting(db, "speedtest_token", body.speedtest_token.strip())
    if body.daily_device_quota_gb is not None:
        await set_setting(db, "daily_device_quota_gb", str(max(0.0, min(5000.0, body.daily_device_quota_gb))))
    if body.sustained_speed_mbps is not None:
        await set_setting(db, "sustained_speed_mbps", str(max(0.0, min(10000.0, body.sustained_speed_mbps))))
    if body.sustained_speed_minutes is not None:
        await set_setting(db, "sustained_speed_minutes", str(max(1, min(120, body.sustained_speed_minutes))))
    if router_changed:
        invalidate_router_session()
    if body.alert_failure_threshold is not None:
        await set_setting(db, "alert_failure_threshold", str(max(1, min(20, body.alert_failure_threshold))))
    if body.discovery_interval_sec is not None:
        await set_setting(db, "discovery_interval_sec", str(max(120, min(3600, body.discovery_interval_sec))))
    if body.ping_interval_sec is not None:
        await set_setting(db, "ping_interval_sec", str(max(10, min(300, body.ping_interval_sec))))
    if body.metrics_retention_days is not None:
        await set_setting(db, "metrics_retention_days", str(max(1, min(30, body.metrics_retention_days))))
    return await read_settings()


@router.post("/api/settings/adguard/test")
async def test_adguard(body: AdGuardTestBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    password = body.password
    if not password:
        raw = await get_all_settings(db)
        password = raw.get("adguard_pass", "")
    return await test_adguard_connection(body.url, body.user, password)


@router.post("/api/settings/router/test")
async def test_router(body: RouterTestBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    raw = await get_all_settings(db)
    provider = (body.provider or raw.get("router_provider") or "miwifi").strip().lower()
    url = body.url.strip() or raw.get("router_url", "")
    username = body.username if body.username != "" else raw.get("router_username", "")
    password = body.password if body.password != "" else raw.get("router_password", "")
    wan_iface = body.wan_iface if body.wan_iface != "" else raw.get("router_wan_iface", "")
    community = body.snmp_community if body.snmp_community != "" else raw.get("router_snmp_community", "public")
    return await test_router_connection(
        url=url,
        password=password,
        provider=provider,
        username=username,
        wan_iface=wan_iface,
        snmp_community=community,
    )


@router.post("/api/targets")
async def create_target(body: PingTargetBody, _: dict = Depends(get_current_user)):
    if body.probe_type not in ("icmp", "http", "tcp"):
        raise HTTPException(status_code=400, detail="probe_type must be icmp, http, or tcp")
    if body.role not in ("gateway", "isp", "service"):
        raise HTTPException(status_code=400, detail="role must be gateway, isp, or service")
    db = await get_db()
    try:
        cur = await db.execute(
            "INSERT INTO ping_targets (name, target, probe_type, role, enabled) VALUES (?, ?, ?, ?, ?)",
            (body.name.strip(), body.target.strip(), body.probe_type, body.role, 1 if body.enabled else 0),
        )
        await db.commit()
    except Exception:
        raise HTTPException(status_code=409, detail="Target already exists")
    async with db.execute("SELECT * FROM ping_targets WHERE id = ?", (cur.lastrowid,)) as cur:
        return {"target": dict(await cur.fetchone())}


@router.put("/api/targets/{target_id}")
async def update_target(target_id: int, body: PingTargetBody, _: dict = Depends(get_current_user)):
    if body.probe_type not in ("icmp", "http", "tcp"):
        raise HTTPException(status_code=400, detail="probe_type must be icmp, http, or tcp")
    if body.role not in ("gateway", "isp", "service"):
        raise HTTPException(status_code=400, detail="role must be gateway, isp, or service")
    db = await get_db()
    await db.execute(
        "UPDATE ping_targets SET name = ?, target = ?, probe_type = ?, role = ?, enabled = ? WHERE id = ?",
        (body.name.strip(), body.target.strip(), body.probe_type, body.role, 1 if body.enabled else 0, target_id),
    )
    await db.commit()
    async with db.execute("SELECT * FROM ping_targets WHERE id = ?", (target_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Target not found")
    return {"target": dict(row)}


@router.delete("/api/targets/{target_id}")
async def delete_target(target_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute("DELETE FROM ping_targets WHERE id = ?", (target_id,))
    await db.commit()
    return {"ok": True}


@router.get("/api/backup/export")
async def export_backup(_: dict = Depends(get_current_user)):
    db = await get_db()
    raw_settings = await get_all_settings(db)
    safe_settings = {k: v for k, v in raw_settings.items() if k in NON_SECRET_SETTING_KEYS}

    async with db.execute(
        "SELECT ip, mac, custom_name, icon, tag, static_ip_label, is_known FROM devices ORDER BY id ASC"
    ) as cur:
        devices = [dict(r) for r in await cur.fetchall()]
    async with db.execute(
        "SELECT pattern, service_name, category, enabled FROM service_rules ORDER BY id ASC"
    ) as cur:
        rules = [dict(r) for r in await cur.fetchall()]
    async with db.execute(
        "SELECT name, target, probe_type, role, enabled FROM ping_targets ORDER BY id ASC"
    ) as cur:
        targets = [dict(r) for r in await cur.fetchall()]

    return {
        "format": "kinetix_backup_v1",
        "exported_at": int(time.time()),
        "settings": safe_settings,
        "devices": devices,
        "service_rules": rules,
        "ping_targets": targets,
    }


@router.post("/api/backup/import")
async def import_backup(body: BackupImportBody, _: dict = Depends(get_current_user)):
    if body.format != "kinetix_backup_v1":
        raise HTTPException(status_code=400, detail="Unsupported backup format")
    db = await get_db()
    counts = {"settings": 0, "devices": 0, "service_rules": 0, "ping_targets": 0}

    for k, v in (body.settings or {}).items():
        if k in NON_SECRET_SETTING_KEYS and v is not None:
            await set_setting(db, k, str(v).strip())
            counts["settings"] += 1

    for d in body.devices or []:
        mac = str(d.get("mac") or "").lower().strip()
        ip = str(d.get("ip") or "").strip()
        if not mac and not ip:
            continue
        row = None
        if mac:
            async with db.execute("SELECT id FROM devices WHERE LOWER(mac) = ? LIMIT 1", (mac,)) as cur:
                row = await cur.fetchone()
        if not row and ip:
            async with db.execute("SELECT id FROM devices WHERE ip = ? LIMIT 1", (ip,)) as cur:
                row = await cur.fetchone()
        if row:
            await db.execute(
                """
                UPDATE devices
                SET custom_name = ?, icon = ?, tag = ?, static_ip_label = ?, is_known = ?
                WHERE id = ?
                """,
                (
                    str(d.get("custom_name") or "")[:80],
                    str(d.get("icon") or "device")[:32],
                    str(d.get("tag") or "Unknown")[:32],
                    str(d.get("static_ip_label") or "")[:64],
                    1 if d.get("is_known", 1) else 0,
                    row["id"],
                ),
            )
            counts["devices"] += 1

    for r in body.service_rules or []:
        pat = str(r.get("pattern") or "").strip().lower()
        sname = str(r.get("service_name") or "").strip()
        cat = str(r.get("category") or "Other").strip()
        en = 1 if r.get("enabled", 1) else 0
        if not pat or not sname:
            continue
        await db.execute(
            """
            INSERT INTO service_rules (pattern, service_name, category, enabled)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(pattern) DO UPDATE SET
                service_name = excluded.service_name,
                category = excluded.category,
                enabled = excluded.enabled
            """,
            (pat, sname, cat, en),
        )
        counts["service_rules"] += 1

    for t in body.ping_targets or []:
        name = str(t.get("name") or "").strip()
        target = str(t.get("target") or "").strip()
        ptype = str(t.get("probe_type") or "icmp")
        role = str(t.get("role") or "service")
        en = 1 if t.get("enabled", 1) else 0
        if not name or not target or ptype not in ("icmp", "http", "tcp") or role not in ("gateway", "isp", "service"):
            continue
        async with db.execute("SELECT id FROM ping_targets WHERE target = ? LIMIT 1", (target,)) as cur:
            existing = await cur.fetchone()
        if existing:
            await db.execute(
                "UPDATE ping_targets SET name = ?, probe_type = ?, role = ?, enabled = ? WHERE id = ?",
                (name, ptype, role, en, existing["id"]),
            )
        else:
            await db.execute(
                "INSERT INTO ping_targets (name, target, probe_type, role, enabled) VALUES (?, ?, ?, ?, ?)",
                (name, target, ptype, role, en),
            )
        counts["ping_targets"] += 1

    await db.commit()
    invalidate_rules_cache()
    return {"ok": True, "restored": counts}


@router.post("/api/settings/speedtest/test")
async def test_speedtest(_: dict = Depends(get_current_user)):
    st = await poll_speedtest_once()
    return {"ok": st.get("state") == "connected", "status": st, "message": st.get("message", "")}


@router.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    if not extract_session_from_ws(ws):
        await ws.close(code=1008, reason="Authentication required")
        return
    await hub.connect("events", ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect("events", ws)
