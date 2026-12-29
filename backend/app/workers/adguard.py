from __future__ import annotations

import asyncio
import fnmatch
import ipaddress
import logging
import re
import time
from datetime import datetime
from typing import Any, Optional

import aiosqlite
import httpx

from ..config import settings
from ..db import get_db, get_setting
from ..ws_manager import hub

logger = logging.getLogger("netmon.adguard")

_status: dict[str, Any] = {
    "state": "initializing",
    "message": "Waiting for first poll",
    "last_poll": None,
    "last_success": None,
    "url": "",
}
_last_query_key: Optional[str] = None
_seen_recent_keys: list[str] = []
_seen_set: set[str] = set()
_last_stats_ts: float = 0.0
_rules_cache: list[dict[str, Any]] = []
_rules_loaded_at: float = 0.0
_services_catalog_cache: list[dict[str, str]] = []
_services_catalog_loaded_at: float = 0.0
DOMAIN_RE = re.compile(r"^[a-z0-9._-]{1,253}$")


def get_adguard_status() -> dict[str, Any]:
    return dict(_status)


def invalidate_rules_cache() -> None:
    global _rules_loaded_at
    _rules_loaded_at = 0.0


async def _load_rules(db: aiosqlite.Connection) -> list[dict[str, Any]]:
    global _rules_cache, _rules_loaded_at
    now = time.monotonic()
    if now - _rules_loaded_at < 30 and _rules_cache:
        return _rules_cache
    async with db.execute("SELECT pattern, service_name, category FROM service_rules WHERE enabled = 1") as cur:
        rows = [dict(r) for r in await cur.fetchall()]
    rows.sort(key=lambda r: len(r["pattern"].lstrip("*.")), reverse=True)
    _rules_cache = rows
    _rules_loaded_at = now
    return rows


def match_domain_rule(domain: str, rules: list[dict[str, Any]]) -> tuple[str, str]:
    d = domain.lower().strip().rstrip(".")
    for r in rules:
        pat = r["pattern"].lower().strip().rstrip(".")
        if pat.startswith("*."):
            suffix = pat[2:]
            if d == suffix or d.endswith("." + suffix) or fnmatch.fnmatch(d, pat):
                return r["service_name"], r["category"]
        elif "*" in pat or "?" in pat:
            if fnmatch.fnmatch(d, pat):
                return r["service_name"], r["category"]
        else:
            if d == pat or d.endswith("." + pat):
                return r["service_name"], r["category"]

    # Fallback: concise apex domain label
    parts = d.split(".")
    if len(parts) >= 2:
        apex = ".".join(parts[-2:])
        return apex, "Other"
    return d or "Unknown", "Other"


def _parse_adguard_time(ts_val: Any) -> int:
    if isinstance(ts_val, (int, float)):
        return int(ts_val)
    if isinstance(ts_val, str) and ts_val:
        try:
            iso = ts_val.replace("Z", "+00:00")
            # Trim nanoseconds if present
            if "." in iso:
                head, tail = iso.split(".", 1)
                for sep in ("+", "-"):
                    if sep in tail:
                        frac, tz = tail.split(sep, 1)
                        iso = f"{head}.{frac[:6]}{sep}{tz}"
                        break
            return int(datetime.fromisoformat(iso).timestamp())
        except Exception:
            pass
    return int(time.time())


import ipaddress

BLOCKED_REASONS = {
    "FilteredBlackList",
    "FilteredSafeBrowsing",
    "FilteredParental",
    "FilteredInvalid",
    "FilteredSafeSearch",
    "FilteredBlockedService",
}


def _is_blocked(entry: dict[str, Any]) -> tuple[bool, str]:
    reason = str(entry.get("reason") or "")
    blocked = reason in BLOCKED_REASONS or reason.startswith("Filtered")
    return blocked, reason


def friendly_client_fallback(ip: str) -> str:
    try:
        addr = ipaddress.ip_address(ip)
        if isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("172.16.0.0/12") and ip.endswith(".1"):
            return "Docker Host"
    except ValueError:
        pass
    return ip


async def test_adguard_connection(url: str, user: str, password: str) -> dict[str, Any]:
    base = url.strip().rstrip("/")
    if not base:
        return {"ok": False, "state": "unconfigured", "message": "AdGuard Home URL is empty."}
    auth = (user, password) if user else None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{base}/control/status", auth=auth)
        if resp.status_code == 200:
            data = resp.json()
            return {
                "ok": True,
                "state": "connected",
                "message": f"Connected to AdGuard Home {data.get('version', '')}".strip(),
                "version": data.get("version", ""),
                "running": data.get("running", True),
                "protection_enabled": data.get("protection_enabled", True),
            }
        if resp.status_code == 401:
            return {
                "ok": False,
                "state": "auth_required",
                "message": "HTTP 401 Unauthorized. Enter your AdGuard Home username and password.",
            }
        if resp.status_code == 403:
            return {
                "ok": False,
                "state": "auth_required",
                "message": "HTTP 403 Forbidden. Check your AdGuard Home credentials.",
            }
        return {
            "ok": False,
            "state": "error",
            "message": f"Unexpected HTTP {resp.status_code} from {base}/control/status",
        }
    except Exception as exc:
        return {"ok": False, "state": "unreachable", "message": f"Cannot reach {base}: {exc}"}


async def _poll_once(client: httpx.AsyncClient) -> None:
    global _last_stats_ts, _seen_recent_keys, _seen_set
    db = await get_db()
    url = (await get_setting(db, "adguard_url", settings.adguard_url)).strip().rstrip("/")
    user = await get_setting(db, "adguard_user", settings.adguard_user)
    password = await get_setting(db, "adguard_pass", settings.adguard_pass)
    now = int(time.time())
    _status["last_poll"] = now
    _status["url"] = url

    if not url:
        _status["state"] = "unconfigured"
        _status["message"] = "AdGuard Home URL not configured."
        return

    auth = (user, password) if user else None

    try:
        resp = await client.get(f"{url}/control/querylog", params={"limit": 100}, auth=auth)
    except Exception as exc:
        _status["state"] = "unreachable"
        _status["message"] = f"Cannot reach {url}: {exc.__class__.__name__}"
        return

    if resp.status_code in (401, 403):
        _status["state"] = "auth_required"
        _status["message"] = "AdGuard Home returned 401 Unauthorized. Set username & password in Events & Settings."
        return

    if resp.status_code != 200:
        _status["state"] = "error"
        _status["message"] = f"AdGuard Home returned HTTP {resp.status_code}."
        return

    _status["state"] = "connected"
    _status["message"] = "Connected"
    _status["last_success"] = now

    payload = resp.json()
    items = payload.get("data") or []
    rules = await _load_rules(db)

    # Device map for IP -> id, display name
    async with db.execute("SELECT id, ip, custom_name, hostname FROM devices") as cur:
        device_map = {
            r["ip"]: {
                "id": r["id"],
                "name": r["custom_name"] or r["hostname"] or r["ip"],
            }
            for r in await cur.fetchall()
        }

    new_rows: list[dict[str, Any]] = []
    # AdGuard returns newest first; process oldest first
    for entry in reversed(items):
        ts_raw = entry.get("time", "")
        question = entry.get("question") or {}
        domain = str(question.get("name") or "").rstrip(".")
        client_ip = str(entry.get("client") or "").strip()
        if not domain or not client_ip:
            continue
        qtype = str(question.get("type") or "A")
        dedup_key = f"{ts_raw}|{client_ip}|{domain}|{qtype}"
        if dedup_key in _seen_set:
            continue

        _seen_set.add(dedup_key)
        _seen_recent_keys.append(dedup_key)
        if len(_seen_recent_keys) > 2500:
            old = _seen_recent_keys.pop(0)
            _seen_set.discard(old)

        ts = _parse_adguard_time(ts_raw)
        blocked, reason = _is_blocked(entry)
        status_str = "blocked" if blocked else "allowed"
        service_name, category = match_domain_rule(domain, rules)
        dev = device_map.get(client_ip)
        device_id = dev["id"] if dev else None
        device_name = dev["name"] if dev else friendly_client_fallback(client_ip)

        # Aggregate hits within a 60s window for same client+domain+status
        async with db.execute(
            """
            SELECT id, hits FROM activity_log
            WHERE client_ip = ? AND domain = ? AND status = ? AND ts >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (client_ip, domain, status_str, ts - 60),
        ) as cur:
            existing = await cur.fetchone()

        if existing:
            new_hits = int(existing["hits"]) + 1
            await db.execute(
                "UPDATE activity_log SET hits = ?, ts = ?, device_id = ?, service_name = ?, category = ? WHERE id = ?",
                (new_hits, ts, device_id, service_name, category, existing["id"]),
            )
            row_out = {
                "id": existing["id"],
                "ts": ts,
                "client_ip": client_ip,
                "device_id": device_id,
                "device_name": device_name,
                "domain": domain,
                "service_name": service_name,
                "category": category,
                "status": status_str,
                "reason": reason,
                "query_type": qtype,
                "hits": new_hits,
            }
        else:
            cur = await db.execute(
                """
                INSERT INTO activity_log (
                    ts, client_ip, device_id, domain, service_name, category, status, reason, query_type, hits
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (ts, client_ip, device_id, domain, service_name, category, status_str, reason, qtype),
            )
            row_out = {
                "id": cur.lastrowid,
                "ts": ts,
                "client_ip": client_ip,
                "device_id": device_id,
                "device_name": device_name,
                "domain": domain,
                "service_name": service_name,
                "category": category,
                "status": status_str,
                "reason": reason,
                "query_type": qtype,
                "hits": 1,
            }
        new_rows.append(row_out)

    if new_rows:
        await db.commit()
        await hub.broadcast("activity", {"type": "activity_batch", "items": new_rows[-50:]})

    # Poll /control/stats every 30s
    if time.monotonic() - _last_stats_ts >= 30:
        _last_stats_ts = time.monotonic()
        try:
            s_resp = await client.get(f"{url}/control/stats", auth=auth)
            if s_resp.status_code == 200:
                sd = s_resp.json()
                await db.execute(
                    """
                    INSERT INTO dns_stats_snapshots (ts, num_dns_queries, num_blocked_filtering, avg_processing_time)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        now,
                        int(sd.get("num_dns_queries") or 0),
                        int(sd.get("num_blocked_filtering") or 0),
                        float(sd.get("avg_processing_time") or 0.0),
                    ),
                )
                await db.commit()
        except Exception:
            pass


async def _get_adguard_cfg(db: aiosqlite.Connection) -> tuple[str, Optional[tuple[str, str]]]:
    url = (await get_setting(db, "adguard_url", settings.adguard_url)).strip().rstrip("/")
    user = await get_setting(db, "adguard_user", settings.adguard_user)
    password = await get_setting(db, "adguard_pass", settings.adguard_pass)
    auth = (user, password) if user else None
    return url, auth


async def apply_adguard_domain_rule(domain: str, action: str) -> dict[str, Any]:
    clean = (domain or "").strip().lower().rstrip(".")
    if not clean or not DOMAIN_RE.match(clean):
        return {"ok": False, "message": "Invalid domain name"}
    if action not in ("allow", "block", "clear"):
        return {"ok": False, "message": "Action must be allow, block, or clear"}

    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}

    exact_targets = {
        f"||{clean}^",
        f"||{clean}^$important",
        f"@@||{clean}^",
        f"@@||{clean}^$important",
    }

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{url}/control/filtering/status", auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard filtering status HTTP {r.status_code}"}
            data = r.json()
            rules: list[str] = list(data.get("user_rules") or [])
            # Never touch $client= scoped rules or comments
            filtered = [line for line in rules if line.strip() not in exact_targets]
            applied_rule = ""
            if action == "allow":
                applied_rule = f"@@||{clean}^$important"
                filtered.append(applied_rule)
            elif action == "block":
                applied_rule = f"||{clean}^$important"
                filtered.append(applied_rule)

            sr = await client.post(
                f"{url}/control/filtering/set_rules",
                json={"rules": filtered},
                auth=auth,
            )
            if sr.status_code != 200:
                return {"ok": False, "message": f"AdGuard set_rules HTTP {sr.status_code}"}
            return {
                "ok": True,
                "domain": clean,
                "action": action,
                "rule": applied_rule,
                "message": (
                    f"Allowlisted {clean}" if action == "allow"
                    else f"Blocked {clean}" if action == "block"
                    else f"Cleared custom rule for {clean}"
                ),
            }
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def get_adguard_services_catalog() -> list[dict[str, str]]:
    global _services_catalog_cache, _services_catalog_loaded_at
    if _services_catalog_cache and (time.monotonic() - _services_catalog_loaded_at) < 3600:
        return _services_catalog_cache
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return []
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{url}/control/blocked_services/all", auth=auth)
            if r.status_code != 200:
                return _services_catalog_cache
            raw = r.json().get("blocked_services") or []
            items = [
                {"id": str(x.get("id") or ""), "name": str(x.get("name") or x.get("id") or "")}
                for x in raw
                if x.get("id")
            ]
            items.sort(key=lambda x: x["name"].lower())
            _services_catalog_cache = items
            _services_catalog_loaded_at = time.monotonic()
            return items
    except Exception:
        return _services_catalog_cache


async def get_adguard_client_blocked_services(ip: str) -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"exists": False, "name": "", "blocked_services": [], "use_global_blocked_services": True, "adguard_connected": False}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{url}/control/clients", auth=auth)
            if r.status_code != 200:
                return {"exists": False, "name": "", "blocked_services": [], "use_global_blocked_services": True, "adguard_connected": False}
            clients = r.json().get("clients") or []
            for c in clients:
                ids = [str(x) for x in (c.get("ids") or [])]
                if ip in ids:
                    return {
                        "exists": True,
                        "name": str(c.get("name") or ""),
                        "blocked_services": list(c.get("blocked_services") or []),
                        "use_global_blocked_services": bool(c.get("use_global_blocked_services", True)),
                        "adguard_connected": True,
                    }
            return {"exists": False, "name": "", "blocked_services": [], "use_global_blocked_services": True, "adguard_connected": True}
    except Exception:
        return {"exists": False, "name": "", "blocked_services": [], "use_global_blocked_services": True, "adguard_connected": False}


async def set_adguard_client_blocked_services(ip: str, display_name: str, services: list[str]) -> dict[str, Any]:
    clean_ip = (ip or "").strip()
    if not clean_ip:
        return {"ok": False, "message": "Device IP is required"}
    clean_svcs = sorted({str(s).strip().lower() for s in services if str(s).strip()})

    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{url}/control/clients", auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard clients HTTP {r.status_code}"}
            clients = r.json().get("clients") or []
            existing = next((c for c in clients if clean_ip in [str(x) for x in (c.get("ids") or [])]), None)

            if existing is not None:
                updated_data = dict(existing)
                updated_data["blocked_services"] = clean_svcs
                updated_data["use_global_blocked_services"] = len(clean_svcs) == 0
                ur = await client.post(
                    f"{url}/control/clients/update",
                    json={"name": existing["name"], "data": updated_data},
                    auth=auth,
                )
                if ur.status_code != 200:
                    return {"ok": False, "message": f"AdGuard update client HTTP {ur.status_code}"}
            else:
                safe_name = f"{display_name.strip() or clean_ip} ({clean_ip})"
                payload = {
                    "name": safe_name,
                    "ids": [clean_ip],
                    "use_global_settings": True,
                    "filtering_enabled": True,
                    "parental_enabled": False,
                    "safebrowsing_enabled": False,
                    "use_global_blocked_services": len(clean_svcs) == 0,
                    "blocked_services": clean_svcs,
                    "tags": [],
                    "upstreams": [],
                }
                ar = await client.post(f"{url}/control/clients/add", json=payload, auth=auth)
                if ar.status_code != 200:
                    return {"ok": False, "message": f"AdGuard add client HTTP {ar.status_code}"}

            return {
                "ok": True,
                "blocked_services": clean_svcs,
                "message": f"Updated blocked services ({len(clean_svcs)} blocked)",
            }
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def adguard_loop() -> None:
    await asyncio.sleep(3)
    async with httpx.AsyncClient(timeout=6.0) as client:
        while True:
            try:
                await _poll_once(client)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("AdGuard poll error: %s", exc)
            await asyncio.sleep(max(2, settings.adguard_poll_sec))
