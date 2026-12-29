from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..auth import extract_session_from_ws, get_current_user
from ..db import get_db
from ..workers.adguard import (
    apply_adguard_domain_rule,
    friendly_client_fallback,
    get_adguard_services_catalog,
    get_adguard_status,
    invalidate_rules_cache,
)
from ..workers.alerts import alert_manager
from ..workers.bandwidth import bandwidth_monitor
from ..ws_manager import hub

router = APIRouter(tags=["activity"])

TIER1_CATEGORIES = {
    "Streaming",
    "Social",
    "Messaging",
    "Gaming",
    "AI",
    "Development",
    "Homelab",
    "Productivity",
    "News",
}
TIER2_CATEGORIES = {"Web", "Ecosystem", "Utilities"}


BACKGROUND_CATEGORIES = {"Infrastructure", "Cloud", "Telemetry", "System", "Ads / Trackers"}
BACKGROUND_PREFIXES = (
    "static.",
    "cdn.",
    "assets.",
    "fonts.",
    "ssl.",
    "api.",
    "public-api.",
    "metrics.",
    "telemetry.",
    "log.",
    "logs.",
    "stats.",
    "pixel.",
    "track.",
    "analytics.",
    "beacon.",
    "ocsp.",
    "crl.",
    "update.",
    "safebrowsing.",
    "clients1.",
    "clients2.",
    "clients3.",
    "clients4.",
    "clients5.",
    "clients6.",
    "signaler-pa.",
    "optimizationguide-pa.",
    "js.",
    "ws.",
    "s.",
    "a.nel.",
    "b.nel.",
    "easylist-downloads.",
    "config.extension.",
    "scontent.",
)
BACKGROUND_APEXES = (
    "gstatic.com",
    "googleapis.com",
    "googletagmanager.com",
    "googletagservices.com",
    "jsdelivr.net",
    "cloudflare.com",
    "cloudflareinsights.com",
    "gravatar.com",
    "w.org",
    "cloudfront.net",
    "amazonaws.com",
    "fastly.net",
    "akamaized.net",
    "akamaihd.net",
    "adblockplus.org",
    "zi-scripts.com",
    "zoominfo.com",
    "bruteprotect.com",
)


def _is_background_domain(domain: str, category: str) -> bool:
    # Streaming media & player subdomains are always active user usage
    if category == "Streaming":
        return False
    if category in BACKGROUND_CATEGORIES:
        return True
    d = (domain or "").lower().strip().rstrip(".")
    if any(d.startswith(p) for p in BACKGROUND_PREFIXES):
        return True
    if any(d == a or d.endswith("." + a) for a in BACKGROUND_APEXES):
        return True
    return False


def _category_tier(category: str) -> int:
    if category in TIER1_CATEGORIES:
        return 1
    if category in TIER2_CATEGORIES:
        return 2
    return 3


class RuleBody(BaseModel):
    pattern: str
    service_name: str
    category: str
    enabled: bool = True


class DomainRuleActionBody(BaseModel):
    domain: str
    action: str


@router.get("/api/activity")
async def get_activity(
    device: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    blocked_only: bool = Query(False),
    search: Optional[str] = Query(None),
    limit: int = Query(150, ge=1, le=500),
    _: dict = Depends(get_current_user),
):
    db = await get_db()
    clauses: list[str] = []
    params: list = []

    if device:
        clauses.append("(a.client_ip = ? OR COALESCE(NULLIF(d.custom_name,''), NULLIF(d.hostname,''), a.client_ip) = ?)")
        params.extend([device, device])
    if category and category != "All":
        clauses.append("a.category = ?")
        params.append(category)
    if blocked_only or status == "blocked":
        clauses.append("a.status = 'blocked'")
    elif status == "allowed":
        clauses.append("a.status = 'allowed'")
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(a.domain LIKE ? OR a.service_name LIKE ? OR a.client_ip LIKE ? OR d.custom_name LIKE ? OR d.hostname LIKE ?)")
        params.extend([like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT a.id, a.ts, a.client_ip, a.device_id,
               COALESCE(NULLIF(d.custom_name, ''), NULLIF(d.hostname, ''), a.client_ip) AS device_name,
               a.domain, a.service_name, a.category, a.status, a.reason, a.query_type, a.hits
        FROM activity_log a
        LEFT JOIN devices d ON d.id = a.device_id OR (a.device_id IS NULL AND d.ip = a.client_ip)
        {where_sql}
        ORDER BY a.ts DESC, a.id DESC
        LIMIT ?
    """
    params.append(limit)
    async with db.execute(sql, params) as cur:
        raw_items = [dict(r) for r in await cur.fetchall()]

    items = []
    for row in raw_items:
        if row["device_name"] == row["client_ip"]:
            row["device_name"] = friendly_client_fallback(row["client_ip"])
        items.append(row)

    summary_sql = f"""
        SELECT COALESCE(SUM(a.hits), 0) AS total_hits,
               COALESCE(SUM(CASE WHEN a.status = 'allowed' THEN a.hits ELSE 0 END), 0) AS allowed_hits,
               COALESCE(SUM(CASE WHEN a.status = 'blocked' THEN a.hits ELSE 0 END), 0) AS blocked_hits
        FROM activity_log a
        LEFT JOIN devices d ON d.id = a.device_id OR (a.device_id IS NULL AND d.ip = a.client_ip)
        {where_sql}
    """
    async with db.execute(summary_sql, params[:-1]) as cur:
        srow = await cur.fetchone()
    summary = {
        "total_hits": int(srow["total_hits"] or 0),
        "allowed_hits": int(srow["allowed_hits"] or 0),
        "blocked_hits": int(srow["blocked_hits"] or 0),
    }

    async with db.execute("SELECT DISTINCT category FROM service_rules ORDER BY category ASC") as cur:
        categories = [r["category"] for r in await cur.fetchall()]
    if "Other" not in categories:
        categories.append("Other")

    return {
        "items": items,
        "categories": categories,
        "summary": summary,
        "adguard": get_adguard_status(),
    }


@router.get("/api/activity/by-device")
async def get_activity_by_device(
    window: int = Query(300, ge=60, le=86400),
    include_background: bool = Query(False),
    _: dict = Depends(get_current_user),
):
    db = await get_db()
    now = int(time.time())
    since = now - window

    # Pull grouped by exact domain within window so we preserve every subdomain
    async with db.execute(
        """
        SELECT a.client_ip,
               MAX(a.device_id) AS device_id,
               COALESCE(NULLIF(MAX(d.custom_name), ''), NULLIF(MAX(d.hostname), ''), a.client_ip) AS device_name,
               COALESCE(MAX(d.mac), '') AS mac,
               COALESCE(MAX(d.tag), 'Unknown') AS tag,
               COALESCE(MAX(d.icon), 'device') AS icon,
               COALESCE(MAX(d.is_online), 1) AS is_online,
               a.domain,
               a.service_name,
               a.category,
               a.status,
               SUM(a.hits) AS hits,
               MAX(a.ts) AS last_ts
        FROM activity_log a
        LEFT JOIN devices d ON d.id = a.device_id OR (a.device_id IS NULL AND d.ip = a.client_ip)
        WHERE a.ts >= ?
        GROUP BY a.client_ip, a.domain, a.service_name, a.category, a.status
        """,
        (since,),
    ) as cur:
        rows = [dict(r) for r in await cur.fetchall()]

    # Live bandwidth lookup keyed by MAC and IP
    bw_snap = bandwidth_monitor.get_live_snapshot()
    bw_by_mac: dict[str, dict[str, Any]] = {}
    bw_by_ip: dict[str, dict[str, Any]] = {}
    for bd in bw_snap.get("devices") or []:
        if bd.get("mac"):
            bw_by_mac[str(bd["mac"]).lower()] = bd
        if bd.get("ip"):
            bw_by_ip[str(bd["ip"])] = bd

    CDN_HINTS = ("static.", "scontent.", "video.", "cdn.", "fonts.", "ssl.", "ytimg.", "fbcdn.", "nflximg.")

    dev_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        ip = r["client_ip"]
        dev_name = r["device_name"]
        if dev_name == ip:
            dev_name = friendly_client_fallback(ip)
        mac = (r["mac"] or "").lower()

        d_entry = dev_map.get(ip)
        if not d_entry:
            bw = (bw_by_mac.get(mac) if mac else None) or bw_by_ip.get(ip)
            d_entry = {
                "client_ip": ip,
                "device_id": r["device_id"],
                "mac": mac,
                "device_name": dev_name,
                "tag": "Servers" if dev_name == "Docker Host" else (r["tag"] or "Unknown"),
                "icon": "server" if dev_name == "Docker Host" else (r["icon"] or "device"),
                "is_online": bool(r["is_online"]),
                "down_bps": int(bw["down_bps"]) if bw else 0,
                "up_bps": int(bw["up_bps"]) if bw else 0,
                "total_hits": 0,
                "blocked_hits": 0,
                "last_ts": 0,
                "is_live": False,
                "_svc_map": {},
                "_allowed_domains": [],
            }
            dev_map[ip] = d_entry

        hits = int(r["hits"] or 0)
        last_ts = int(r["last_ts"] or 0)
        domain = str(r["domain"] or "").strip()
        d_entry["total_hits"] += hits
        if last_ts > d_entry["last_ts"]:
            d_entry["last_ts"] = last_ts

        if r["status"] == "blocked":
            d_entry["blocked_hits"] += hits
        else:
            tier = _category_tier(r["category"])
            is_bg = _is_background_domain(domain, r["category"])
            is_live_dom = (now - last_ts) <= 120
            d_entry["_allowed_domains"].append(
                {
                    "domain": domain,
                    "service_name": r["service_name"],
                    "category": r["category"],
                    "hits": hits,
                    "last_ts": last_ts,
                    "is_live": is_live_dom,
                    "tier": tier,
                    "background": is_bg,
                }
            )
            svc_key = (r["service_name"], r["category"])
            svc = d_entry["_svc_map"].get(svc_key)
            if not svc:
                svc = {
                    "service_name": r["service_name"],
                    "category": r["category"],
                    "hits": 0,
                    "last_ts": 0,
                    "is_live": False,
                    "tier": tier,
                    "background": is_bg,
                    "_domains": [],
                }
                d_entry["_svc_map"][svc_key] = svc
            svc["hits"] += hits
            if last_ts > svc["last_ts"]:
                svc["last_ts"] = last_ts
            svc["is_live"] = svc["is_live"] or is_live_dom
            if not is_bg:
                svc["background"] = False
            if domain:
                svc["_domains"].append(
                    {
                        "domain": domain,
                        "hits": hits,
                        "last_ts": last_ts,
                        "is_live": is_live_dom,
                        "background": is_bg,
                    }
                )

    devices_out: list[dict[str, Any]] = []
    for d in dev_map.values():
        svc_map = d.pop("_svc_map")
        allowed_domains = d.pop("_allowed_domains")
        allowed_domains.sort(key=lambda x: (x["last_ts"], x["hits"]), reverse=True)

        # Strictly pick the most recent non-background domain (no tier override)
        user_domains = [dm for dm in allowed_domains if not dm["background"]]
        last_dom = user_domains[0] if user_domains else (allowed_domains[0] if allowed_domains else None)

        d["last_domain"] = last_dom["domain"] if last_dom else ""
        d["last_domain_ts"] = last_dom["last_ts"] if last_dom else 0
        d["last_domain_service"] = last_dom["service_name"] if last_dom else ""
        d["recent_domains"] = (allowed_domains if include_background else (user_domains or allowed_domains))[:20]

        allowed_svcs = []
        for s in svc_map.values():
            doms = s.pop("_domains")
            doms.sort(
                key=lambda x: (
                    0 if x["background"] else 1,
                    x["last_ts"],
                    x["hits"],
                ),
                reverse=True,
            )
            s["top_domain"] = doms[0]["domain"] if doms else ""
            s["domains"] = doms[:5]
            allowed_svcs.append(s)

        active_svcs = [s for s in allowed_svcs if not s["background"]]
        if include_background:
            chosen = allowed_svcs
        else:
            chosen = active_svcs if active_svcs else allowed_svcs[:3]

        # Strict chronological sort: most recently accessed first
        chosen.sort(key=lambda s: (s["last_ts"], s["hits"]), reverse=True)
        d["services"] = chosen[:10]
        d["has_live_primary"] = any(s["is_live"] and not s["background"] for s in allowed_svcs)
        d["is_live"] = (now - d["last_ts"]) <= 120 if d["last_ts"] else False
        devices_out.append(d)

    devices_out.sort(
        key=lambda d: (
            1 if d["has_live_primary"] else 0,
            1 if d["is_live"] else 0,
            d["down_bps"] + d["up_bps"],
            d["last_ts"],
        ),
        reverse=True,
    )

    return {
        "window": window,
        "ts": now,
        "adguard": get_adguard_status(),
        "devices": devices_out,
    }


@router.get("/api/rules")
async def list_rules(_: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT * FROM service_rules ORDER BY category ASC, service_name ASC, pattern ASC") as cur:
        rules = [dict(r) for r in await cur.fetchall()]
    return {"rules": rules}


@router.post("/api/rules")
async def create_rule(body: RuleBody, _: dict = Depends(get_current_user)):
    pattern = body.pattern.strip().lower()
    if not pattern:
        raise HTTPException(status_code=400, detail="Pattern is required")
    db = await get_db()
    try:
        cur = await db.execute(
            "INSERT INTO service_rules (pattern, service_name, category, enabled) VALUES (?, ?, ?, ?)",
            (pattern, body.service_name.strip(), body.category.strip(), 1 if body.enabled else 0),
        )
        await db.commit()
    except Exception:
        raise HTTPException(status_code=409, detail="A rule with that domain pattern already exists")
    invalidate_rules_cache()
    async with db.execute("SELECT * FROM service_rules WHERE id = ?", (cur.lastrowid,)) as cur:
        return {"rule": dict(await cur.fetchone())}


@router.put("/api/rules/{rule_id}")
async def update_rule(rule_id: int, body: RuleBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute(
        "UPDATE service_rules SET pattern = ?, service_name = ?, category = ?, enabled = ? WHERE id = ?",
        (body.pattern.strip().lower(), body.service_name.strip(), body.category.strip(), 1 if body.enabled else 0, rule_id),
    )
    await db.commit()
    invalidate_rules_cache()
    async with db.execute("SELECT * FROM service_rules WHERE id = ?", (rule_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Rule not found")
    return {"rule": dict(row)}


@router.delete("/api/rules/{rule_id}")
async def delete_rule(rule_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    await db.execute("DELETE FROM service_rules WHERE id = ?", (rule_id,))
    await db.commit()
    invalidate_rules_cache()
    return {"ok": True}


@router.get("/api/adguard/services")
async def list_adguard_services(_: dict = Depends(get_current_user)):
    items = await get_adguard_services_catalog()
    return {"services": items}


@router.post("/api/activity/domain-rule")
async def set_domain_rule(body: DomainRuleActionBody, _: dict = Depends(get_current_user)):
    res = await apply_adguard_domain_rule(body.domain, body.action)
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("message") or "AdGuard rule update failed")
    db = await get_db()
    await alert_manager.emit_event(
        db,
        severity="info",
        source="adguard:rule",
        title=res["message"],
        detail=res.get("rule") or f"Removed custom rule for {res['domain']}",
    )
    return res


@router.websocket("/ws/activity")
async def ws_activity(ws: WebSocket):
    if not extract_session_from_ws(ws):
        await ws.close(code=1008, reason="Authentication required")
        return
    await hub.connect("activity", ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect("activity", ws)
