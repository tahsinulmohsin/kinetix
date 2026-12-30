from __future__ import annotations

import asyncio
import fnmatch
import ipaddress
import logging
import re
import socket
import time
from datetime import datetime
from typing import Any, Optional

import aiosqlite
import httpx

from ..config import settings
from ..db import get_db, get_setting, set_setting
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


async def get_device_ipv6_addrs(mac: str) -> list[str]:
    clean_mac = (mac or "").strip().lower()
    if not clean_mac:
        return []
    try:
        proc = await asyncio.create_subprocess_exec(
            "ip", "-6", "neigh", "show",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=3.0)
    except Exception:
        return []
    found: list[str] = []
    for line in stdout.decode("utf-8", errors="ignore").splitlines():
        parts = line.split()
        if not parts or "FAILED" in parts:
            continue
        if "lladdr" not in parts:
            continue
        try:
            ll_idx = parts.index("lladdr")
            ll_mac = parts[ll_idx + 1].strip().lower()
        except (ValueError, IndexError):
            continue
        if ll_mac != clean_mac:
            continue
        addr_s = parts[0].split("%", 1)[0].strip()
        try:
            addr = ipaddress.ip_address(addr_s)
        except ValueError:
            continue
        if addr.version == 6 and not addr.is_loopback and addr_s not in found:
            found.append(addr_s)
    return found


async def clear_adguard_dns_cache() -> bool:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return False
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.post(f"{url}/control/cache_clear", auth=auth)
            return r.status_code == 200
    except Exception:
        return False


def _merge_client_ids(existing_ids: list[str], primary_ip: str, ipv6_addrs: list[str]) -> list[str]:
    merged: list[str] = []
    for x in [*existing_ids, primary_ip, *ipv6_addrs]:
        sx = str(x).strip()
        if sx and sx not in merged:
            merged.append(sx)
    return merged


def _find_client_by_ips(clients: list[dict[str, Any]], target_ips: list[str]) -> Optional[dict[str, Any]]:
    targets = {t.strip().lower() for t in target_ips if t.strip()}
    for c in clients:
        ids = {str(x).strip().lower() for x in (c.get("ids") or [])}
        if ids & targets:
            return c
    return None


async def set_adguard_client_blocked_services(
    ip: str,
    display_name: str,
    services: list[str],
    mac: str = "",
) -> dict[str, Any]:
    clean_ip = (ip or "").strip()
    if not clean_ip:
        return {"ok": False, "message": "Device IP is required"}
    clean_svcs = sorted({str(s).strip().lower() for s in services if str(s).strip()})
    ipv6_addrs = await get_device_ipv6_addrs(mac) if mac else []
    target_ips = [clean_ip, *ipv6_addrs]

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
            existing = _find_client_by_ips(clients, target_ips)

            if existing is not None:
                updated_data = dict(existing)
                updated_data["ids"] = _merge_client_ids(list(existing.get("ids") or []), clean_ip, ipv6_addrs)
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
                    "ids": _merge_client_ids([], clean_ip, ipv6_addrs),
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


NSFW_FILTER_URL = "https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/nsfw.txt"
NSFW_FILTER_NAME = "Kinetix Adult / NSFW Blocklist (HaGeZi)"

BLOCK_CATEGORIES: list[dict[str, Any]] = [
    {
        "id": "adult_dating",
        "name": "Adult & Dating",
        "description": "Adult platforms, dating apps, and imageboards",
        "services": ["onlyfans", "tinder", "grindr", "plenty_of_fish", "4chan"],
    },
    {
        "id": "social",
        "name": "Social Media",
        "description": "Social networks and short-form feeds",
        "services": [
            "facebook", "instagram", "tiktok", "twitter", "snapchat",
            "reddit", "pinterest", "linkedin", "tumblr", "bluesky",
            "mastodon", "9gag", "vk", "weibo", "xiaohongshu",
        ],
    },
    {
        "id": "streaming",
        "name": "Streaming & Video",
        "description": "Video, movie, anime, and music streaming",
        "services": [
            "youtube", "netflix", "twitch", "disneyplus", "amazon_streaming",
            "apple_streaming", "hbomax", "max", "hulu", "crunchyroll",
            "dailymotion", "vimeo", "bilibili", "spotify", "soundcloud",
            "deezer", "tidal",
        ],
    },
    {
        "id": "gaming",
        "name": "Gaming",
        "description": "Game stores, consoles, and multiplayer platforms",
        "services": [
            "steam", "roblox", "epic_games", "minecraft", "valorant",
            "leagueoflegends", "riot_games", "playstation", "xboxlive",
            "nintendo", "activision_blizzard", "electronic_arts",
            "ubisoft", "rockstar_games",
        ],
    },
    {
        "id": "messaging",
        "name": "Messaging",
        "description": "Chat and voice messaging apps",
        "services": [
            "whatsapp", "telegram", "discord", "viber", "signal",
            "wechat", "line", "kakaotalk", "slack", "microsoft_teams",
        ],
    },
    {
        "id": "gambling",
        "name": "Gambling & Betting",
        "description": "Sports betting and online gambling services",
        "services": ["betano", "betfair", "betway", "blaze", "fdj_united"],
    },
    {
        "id": "ai",
        "name": "AI Tools",
        "description": "Conversational AI assistants and chatbots",
        "services": [
            "chatgpt", "claude", "gemini", "copilot", "deepseek",
            "grok", "perplexity", "meta_ai", "qwen",
        ],
    },
    {
        "id": "shopping",
        "name": "Shopping",
        "description": "E-commerce marketplaces",
        "services": ["amazon", "aliexpress", "ebay", "shein", "shopee", "temu", "lazada"],
    },
    {
        "id": "bypass",
        "name": "DNS Bypass Prevention",
        "description": "Block private relay endpoints that bypass DNS filtering",
        "services": ["icloud_private_relay"],
    },
]


def normalize_block_domain(raw: str) -> str:
    s = (raw or "").strip().lower()
    for prefix in ("https://", "http://"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if ":" in s:
        s = s.split(":", 1)[0]
    s = s.strip(".")
    if s.startswith("*."):
        s = s[2:]
    if not s or "." not in s or not DOMAIN_RE.match(s):
        return ""
    return s


async def get_adguard_global_blocking() -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    empty = {
        "adguard_connected": False,
        "parental_enabled": False,
        "nsfw_list_enabled": False,
        "nsfw_list_rules_count": 0,
        "safe_search_enabled": False,
        "blocked_services": [],
        "blocking_mode": "default",
        "blocking_ipv4": "",
        "blocking_ipv6": "",
    }
    if not url:
        return empty
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r_par, r_ss, r_bs, r_dns, r_flt = await asyncio.gather(
                client.get(f"{url}/control/parental/status", auth=auth),
                client.get(f"{url}/control/safesearch/status", auth=auth),
                client.get(f"{url}/control/blocked_services/get", auth=auth),
                client.get(f"{url}/control/dns_info", auth=auth),
                client.get(f"{url}/control/filtering/status", auth=auth),
            )
            if r_dns.status_code != 200:
                return empty
            par = r_par.json() if r_par.status_code == 200 else {}
            ss = r_ss.json() if r_ss.status_code == 200 else {}
            bs = r_bs.json() if r_bs.status_code == 200 else {}
            dns = r_dns.json() if r_dns.status_code == 200 else {}
            flt = r_flt.json() if r_flt.status_code == 200 else {}

            nsfw_enabled = False
            nsfw_rules = 0
            for f in flt.get("filters") or []:
                furl = str(f.get("url") or "").lower()
                fname = str(f.get("name") or "").lower()
                if furl == NSFW_FILTER_URL.lower() or "nsfw" in furl or "adult / nsfw" in fname:
                    nsfw_enabled = bool(f.get("enabled", False))
                    nsfw_rules = int(f.get("rules_count") or 0)
                    break

            return {
                "adguard_connected": True,
                "parental_enabled": bool(par.get("enabled", False)),
                "nsfw_list_enabled": nsfw_enabled,
                "nsfw_list_rules_count": nsfw_rules,
                "safe_search_enabled": bool(ss.get("enabled", False)),
                "blocked_services": list(bs.get("ids") or []),
                "blocking_mode": str(dns.get("blocking_mode") or "default"),
                "blocking_ipv4": str(dns.get("blocking_ipv4") or ""),
                "blocking_ipv6": str(dns.get("blocking_ipv6") or ""),
            }
    except Exception:
        return empty


async def set_adguard_global_parental(enabled: bool) -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}
    ep = "/control/parental/enable" if enabled else "/control/parental/disable"
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.post(f"{url}{ep}", auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard parental HTTP {r.status_code}"}
            return {"ok": True, "enabled": enabled}
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def set_adguard_nsfw_blocklist(enabled: bool) -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(f"{url}/control/filtering/status", auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard filtering status HTTP {r.status_code}"}
            filters = r.json().get("filters") or []
            existing = None
            for f in filters:
                furl = str(f.get("url") or "").lower()
                fname = str(f.get("name") or "").lower()
                if furl == NSFW_FILTER_URL.lower() or "nsfw" in furl or "adult / nsfw" in fname:
                    existing = f
                    break
            if existing is None:
                if not enabled:
                    return {"ok": True, "enabled": False, "rules_count": 0}
                ar = await client.post(
                    f"{url}/control/filtering/add_url",
                    json={"name": NSFW_FILTER_NAME, "url": NSFW_FILTER_URL, "whitelist": False},
                    auth=auth,
                )
                if ar.status_code != 200:
                    return {"ok": False, "message": f"AdGuard add_url HTTP {ar.status_code}: {ar.text[:120]}"}
            else:
                sr = await client.post(
                    f"{url}/control/filtering/set_url",
                    json={
                        "url": existing["url"],
                        "data": {
                            "name": existing.get("name") or NSFW_FILTER_NAME,
                            "url": existing["url"],
                            "enabled": enabled,
                        },
                        "whitelist": False,
                    },
                    auth=auth,
                )
                if sr.status_code != 200:
                    return {"ok": False, "message": f"AdGuard set_url HTTP {sr.status_code}"}
            if enabled:
                try:
                    await client.post(
                        f"{url}/control/filtering/refresh",
                        json={"whitelist": False},
                        auth=auth,
                    )
                except Exception as ref_exc:
                    logger.warning("AdGuard filtering refresh failed: %s", ref_exc)
            return {"ok": True, "enabled": enabled}
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def set_adguard_global_safesearch(enabled: bool) -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            cur_r = await client.get(f"{url}/control/safesearch/status", auth=auth)
            payload = cur_r.json() if cur_r.status_code == 200 else {
                "bing": True, "duckduckgo": True, "ecosia": True,
                "google": True, "pixabay": True, "yandex": True, "youtube": True,
            }
            payload["enabled"] = bool(enabled)
            r = await client.put(f"{url}/control/safesearch/settings", json=payload, auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard safesearch HTTP {r.status_code}"}
            return {"ok": True, "enabled": enabled}
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def set_adguard_global_blocked_services(service_ids: list[str]) -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}
    clean_ids = sorted({str(s).strip().lower() for s in service_ids if str(s).strip()})
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            gr = await client.get(f"{url}/control/blocked_services/get", auth=auth)
            schedule = (gr.json().get("schedule") if gr.status_code == 200 else None) or {"time_zone": "Asia/Dhaka"}
            ur = await client.put(
                f"{url}/control/blocked_services/update",
                json={"ids": clean_ids, "schedule": schedule},
                auth=auth,
            )
            if ur.status_code != 200:
                # Fallback for older AdGuard Home releases
                pr = await client.post(f"{url}/control/blocked_services/set", json=clean_ids, auth=auth)
                if pr.status_code != 200:
                    return {"ok": False, "message": f"AdGuard blocked_services HTTP {ur.status_code}"}
            return {"ok": True, "blocked_services": clean_ids}
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


def detect_host_lan_ipv6(fallback: str = "") -> str:
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.connect(("2606:4700:4700::1111", 80))
            ip6 = str(s.getsockname()[0] or "").split("%", 1)[0].strip()
            if ip6:
                addr = ipaddress.ip_address(ip6)
                if addr.version == 6 and not addr.is_loopback and not addr.is_link_local:
                    return ip6
    except Exception:
        pass
    return fallback


async def set_adguard_blocking_mode(mode: str, ipv4: str = "", ipv6: str = "") -> dict[str, Any]:
    if mode not in ("default", "custom_ip"):
        return {"ok": False, "message": "Mode must be default or custom_ip"}
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}
    payload: dict[str, Any] = {"blocking_mode": mode}
    if mode == "custom_ip":
        if not ipv4.strip():
            return {"ok": False, "message": "Block page IPv4 address is required for custom_ip mode"}
        payload["blocking_ipv4"] = ipv4.strip()
        payload["blocking_ipv6"] = ipv6.strip() or detect_host_lan_ipv6()
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.post(f"{url}/control/dns_config", json=payload, auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard dns_config HTTP {r.status_code}: {r.text[:120]}"}
            return {
                "ok": True,
                "blocking_mode": mode,
                "blocking_ipv4": payload.get("blocking_ipv4", ""),
                "blocking_ipv6": payload.get("blocking_ipv6", ""),
            }
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def get_adguard_client_policy(ip: str) -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    default_out = {
        "exists": False,
        "name": "",
        "parental_enabled": False,
        "safe_search_enabled": False,
        "blocked_services": [],
        "use_global_settings": True,
        "use_global_blocked_services": True,
        "adguard_connected": False,
    }
    if not url or not ip:
        return default_out
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{url}/control/clients", auth=auth)
            if r.status_code != 200:
                return default_out
            clients = r.json().get("clients") or []
            for c in clients:
                ids = [str(x) for x in (c.get("ids") or [])]
                if ip in ids:
                    ss = c.get("safe_search") or {}
                    return {
                        "exists": True,
                        "name": str(c.get("name") or ""),
                        "parental_enabled": bool(c.get("parental_enabled", False)),
                        "safe_search_enabled": bool(ss.get("enabled", False)) if isinstance(ss, dict) else False,
                        "blocked_services": list(c.get("blocked_services") or []),
                        "use_global_settings": bool(c.get("use_global_settings", True)),
                        "use_global_blocked_services": bool(c.get("use_global_blocked_services", True)),
                        "adguard_connected": True,
                    }
            return {**default_out, "adguard_connected": True}
    except Exception:
        return default_out


async def set_adguard_client_policy(
    ip: str,
    display_name: str,
    parental_enabled: Optional[bool] = None,
    safe_search_enabled: Optional[bool] = None,
    blocked_services: Optional[list[str]] = None,
    mac: str = "",
) -> dict[str, Any]:
    clean_ip = (ip or "").strip()
    if not clean_ip:
        return {"ok": False, "message": "Device IP is required"}
    ipv6_addrs = await get_device_ipv6_addrs(mac) if mac else []
    target_ips = [clean_ip, *ipv6_addrs]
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
            existing = _find_client_by_ips(clients, target_ips)

            default_ss = {
                "enabled": False, "bing": True, "duckduckgo": True, "ecosia": True,
                "google": True, "pixabay": True, "yandex": True, "youtube": True,
            }

            if existing is not None:
                data = dict(existing)
                data["ids"] = _merge_client_ids(list(existing.get("ids") or []), clean_ip, ipv6_addrs)
                ss = dict(data.get("safe_search") or default_ss)
                if parental_enabled is not None:
                    data["parental_enabled"] = bool(parental_enabled)
                if safe_search_enabled is not None:
                    ss["enabled"] = bool(safe_search_enabled)
                    if bool(safe_search_enabled):
                        for k in ("bing", "duckduckgo", "ecosia", "google", "pixabay", "yandex", "youtube"):
                            ss.setdefault(k, True)
                            ss[k] = True
                    data["safe_search"] = ss
                if parental_enabled is not None or safe_search_enabled is not None:
                    any_custom_safety = bool(data.get("parental_enabled", False)) or bool(
                        (data.get("safe_search") or {}).get("enabled", False)
                    )
                    if any_custom_safety:
                        data["use_global_settings"] = False
                    elif bool(data.get("filtering_enabled", True)):
                        data["use_global_settings"] = True
                if blocked_services is not None:
                    clean_svcs = sorted({str(s).strip().lower() for s in blocked_services if str(s).strip()})
                    data["blocked_services"] = clean_svcs
                    data["use_global_blocked_services"] = len(clean_svcs) == 0
                ur = await client.post(
                    f"{url}/control/clients/update",
                    json={"name": existing["name"], "data": data},
                    auth=auth,
                )
                if ur.status_code != 200:
                    return {"ok": False, "message": f"AdGuard update client HTTP {ur.status_code}"}
                out_data = data
            else:
                ss = dict(default_ss)
                if safe_search_enabled is not None:
                    ss["enabled"] = bool(safe_search_enabled)
                clean_svcs = (
                    sorted({str(s).strip().lower() for s in blocked_services if str(s).strip()})
                    if blocked_services is not None
                    else []
                )
                use_global = not (bool(parental_enabled) or bool(safe_search_enabled))
                out_data = {
                    "name": f"{display_name.strip() or clean_ip} ({clean_ip})",
                    "ids": _merge_client_ids([], clean_ip, ipv6_addrs),
                    "use_global_settings": use_global,
                    "filtering_enabled": True,
                    "parental_enabled": bool(parental_enabled) if parental_enabled is not None else False,
                    "safebrowsing_enabled": False,
                    "safe_search": ss,
                    "use_global_blocked_services": len(clean_svcs) == 0,
                    "blocked_services": clean_svcs,
                    "tags": [],
                    "upstreams": [],
                }
                ar = await client.post(f"{url}/control/clients/add", json=out_data, auth=auth)
                if ar.status_code != 200:
                    return {"ok": False, "message": f"AdGuard add client HTTP {ar.status_code}"}

            return {
                "ok": True,
                "parental_enabled": bool(out_data.get("parental_enabled", False)),
                "safe_search_enabled": bool((out_data.get("safe_search") or {}).get("enabled", False)),
                "blocked_services": list(out_data.get("blocked_services") or []),
                "use_global_settings": bool(out_data.get("use_global_settings", True)),
            }
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


def _rule_targets_device(line: str, domain: str, device_ip: str) -> bool:
    s = line.strip()
    if not (s.startswith(f"||{domain}^") or s.startswith(f"@@||{domain}^")):
        return False
    m = re.search(r"\$client='([^']+)'", s)
    if not m:
        return False
    members = {p.strip() for p in m.group(1).split("|") if p.strip()}
    return device_ip in members


async def apply_adguard_scoped_domain_rule(
    domain: str,
    scope: str,
    device_ip: str = "",
    block: bool = True,
    device_ips: Optional[list[str]] = None,
) -> dict[str, Any]:
    clean = normalize_block_domain(domain)
    if not clean:
        return {"ok": False, "message": "Enter a valid domain name (for example, example.com)"}
    if scope not in ("global", "device"):
        return {"ok": False, "message": "Scope must be global or device"}
    if scope == "device" and not device_ip.strip():
        return {"ok": False, "message": "Device IP is required for per-device rules"}

    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}

    ip_s = device_ip.strip()
    if scope == "global":
        target_rule = f"||{clean}^$important"
        remove_set = {
            f"||{clean}^",
            f"||{clean}^$important",
            f"@@||{clean}^",
            f"@@||{clean}^$important",
        }
    else:
        all_ips: list[str] = []
        for cand in [ip_s, *(device_ips or [])]:
            c = cand.strip()
            if c and c not in all_ips:
                all_ips.append(c)
        client_expr = "|".join(all_ips)
        target_rule = f"||{clean}^$client='{client_expr}',important"
        remove_set = set()

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{url}/control/filtering/status", auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard filtering status HTTP {r.status_code}"}
            rules: list[str] = list(r.json().get("user_rules") or [])
            # Preserve all comments and unrelated $client= rules
            if scope == "global":
                filtered = [line for line in rules if line.strip() not in remove_set]
            else:
                filtered = [line for line in rules if not _rule_targets_device(line, clean, ip_s)]
            if block:
                filtered.append(target_rule)
            sr = await client.post(
                f"{url}/control/filtering/set_rules",
                json={"rules": filtered},
                auth=auth,
            )
            if sr.status_code != 200:
                return {"ok": False, "message": f"AdGuard set_rules HTTP {sr.status_code}"}
            return {"ok": True, "domain": clean, "rule": target_rule if block else ""}
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def get_blocking_diagnostics() -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    host_ip = detect_host_lan_ip()
    router_url = await get_setting(db, "router_url", "") or f"http://{settings.gateway_ip}"

    ipv6_nameservers: list[str] = []
    try:
        with open("/etc/resolv.conf", "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if not s.startswith("nameserver"):
                    continue
                parts = s.split()
                if len(parts) < 2:
                    continue
                ns = parts[1].split("%", 1)[0].strip()
                try:
                    addr = ipaddress.ip_address(ns)
                except ValueError:
                    continue
                if addr.version == 6 and not addr.is_loopback and ns not in ipv6_nameservers:
                    ipv6_nameservers.append(ns)
    except Exception:
        pass

    protection_enabled = True
    filtering_enabled = True
    adguard_bridge_mode = False
    ipv6_queries_seen = False

    if url:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r_st, r_flt, r_ql = await asyncio.gather(
                    client.get(f"{url}/control/status", auth=auth),
                    client.get(f"{url}/control/filtering/status", auth=auth),
                    client.get(f"{url}/control/querylog", params={"limit": 200}, auth=auth),
                )
                if r_st.status_code == 200:
                    st = r_st.json()
                    protection_enabled = bool(st.get("protection_enabled", True))
                    dns_addrs = [str(a).strip() for a in (st.get("dns_addresses") or []) if str(a).strip()]
                    if dns_addrs:
                        docker_net = ipaddress.ip_network(DOCKER_CIDR)
                        has_lan_ip = any(a == host_ip for a in dns_addrs)
                        only_private_bridge = True
                        for a in dns_addrs:
                            if a in ("127.0.0.1", "::1"):
                                continue
                            try:
                                ad = ipaddress.ip_address(a)
                                if ad.version == 4 and ad in docker_net:
                                    continue
                            except ValueError:
                                pass
                            only_private_bridge = False
                            break
                        adguard_bridge_mode = (not has_lan_ip) and only_private_bridge
                if r_flt.status_code == 200:
                    filtering_enabled = bool(r_flt.json().get("enabled", True))
                if r_ql.status_code == 200:
                    for item in r_ql.json().get("data") or []:
                        cip = str(item.get("client") or "").strip()
                        if ":" in cip and cip != "::1":
                            ipv6_queries_seen = True
                            break
        except Exception:
            pass

    return {
        "ipv6_dns_bypass": bool(ipv6_nameservers and not ipv6_queries_seen),
        "ipv6_nameservers": ipv6_nameservers,
        "adguard_bridge_mode": bool(adguard_bridge_mode),
        "adguard_protection_enabled": bool(protection_enabled),
        "adguard_filtering_enabled": bool(filtering_enabled),
        "router_url": router_url,
        "host_lan_ip": host_ip,
    }


DOCKER_CIDR = "172.16.0.0/12"
DOCKER_FALLBACK_GATEWAYS = [
    "172.17.0.1",
    "172.18.0.1",
    "172.19.0.1",
    "172.20.0.1",
    "172.21.0.1",
]
_HOMELAB_SAFE_SEARCH_OFF = {
    "enabled": False,
    "bing": False,
    "duckduckgo": False,
    "ecosia": False,
    "google": False,
    "pixabay": False,
    "yandex": False,
    "youtube": False,
}


def detect_host_lan_ip(fallback: str = "192.168.31.10") -> str:
    try:
        target = (settings.gateway_ip or "1.1.1.1").strip() or "1.1.1.1"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((target, 80))
            ip = str(s.getsockname()[0] or "").strip()
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    return fallback


def _parse_extra_ip_tokens(extra_csv: str) -> tuple[list[str], list[str]]:
    valid: list[str] = []
    invalid: list[str] = []
    for raw in re.split(r"[\s,;]+", extra_csv or ""):
        tok = raw.strip()
        if not tok:
            continue
        try:
            net = ipaddress.ip_network(tok, strict=False)
            norm = str(net.network_address) if (
                (net.version == 4 and net.prefixlen == 32)
                or (net.version == 6 and net.prefixlen == 128)
            ) else str(net)
            if norm not in valid:
                valid.append(norm)
        except ValueError:
            invalid.append(tok)
    return valid, invalid


def get_expected_homelab_ids(extra_csv: str = "", include_docker_cidr: bool = True) -> list[str]:
    host_ip = detect_host_lan_ip()
    ordered = ["127.0.0.1", "::1", host_ip, "172.21.0.1"]
    if include_docker_cidr:
        ordered.append(DOCKER_CIDR)
    else:
        ordered.extend(DOCKER_FALLBACK_GATEWAYS)
    extra_valid, _ = _parse_extra_ip_tokens(extra_csv)
    ordered.extend(extra_valid)
    dedup: list[str] = []
    for item in ordered:
        s = item.strip()
        if s and s not in dedup:
            dedup.append(s)
    return dedup


def _id_covered_by(candidate: str, current_ids: list[str]) -> bool:
    if candidate in current_ids:
        return True
    try:
        cand_net = ipaddress.ip_network(candidate, strict=False)
    except ValueError:
        return False
    for cur in current_ids:
        try:
            cur_net = ipaddress.ip_network(cur, strict=False)
        except ValueError:
            continue
        if cur_net.version == cand_net.version and cand_net.subnet_of(cur_net):
            return True
    return False


def is_protected_homelab_ip(ip: str, extra_csv: str = "") -> bool:
    clean = (ip or "").strip()
    if not clean:
        return False
    if clean in (settings.gateway_ip, detect_host_lan_ip(), "127.0.0.1", "::1"):
        return True
    try:
        addr = ipaddress.ip_address(clean)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    try:
        if addr in ipaddress.ip_network(DOCKER_CIDR):
            return True
    except ValueError:
        pass
    extra_valid, _ = _parse_extra_ip_tokens(extra_csv)
    for tok in extra_valid:
        try:
            if addr in ipaddress.ip_network(tok, strict=False):
                return True
        except ValueError:
            continue
    return False


def _find_homelab_client(clients: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    for c in clients:
        if str(c.get("name") or "").strip().lower() == "homelab":
            return c
    for c in clients:
        ids = [str(x).strip() for x in (c.get("ids") or [])]
        if "127.0.0.1" in ids or "172.21.0.1" in ids:
            return c
    return None


async def get_homelab_exemption_status() -> dict[str, Any]:
    db = await get_db()
    url, auth = await _get_adguard_cfg(db)
    custom_ips = await get_setting(db, "homelab_exempt_ips", "")
    expected_ids = get_expected_homelab_ids(custom_ips, include_docker_cidr=True)
    empty: dict[str, Any] = {
        "adguard_connected": False,
        "protected": False,
        "client_name": "Homelab",
        "current_ids": [],
        "expected_ids": expected_ids,
        "missing_ids": expected_ids,
        "issues": ["AdGuard Home is not connected"],
        "use_global_settings": True,
        "filtering_enabled": True,
        "use_global_blocked_services": True,
        "custom_ips": custom_ips,
    }
    if not url:
        return empty
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{url}/control/clients", auth=auth)
            if r.status_code != 200:
                return empty
            clients = r.json().get("clients") or []
            hc = _find_homelab_client(clients)
            if hc is None:
                return {
                    **empty,
                    "adguard_connected": True,
                    "issues": ["AdGuard Home has no persistent Homelab exemption client yet"],
                }
            current_ids = [str(x).strip() for x in (hc.get("ids") or []) if str(x).strip()]
            use_global_settings = bool(hc.get("use_global_settings", True))
            filtering_enabled = bool(hc.get("filtering_enabled", True))
            parental_enabled = bool(hc.get("parental_enabled", False))
            safebrowsing_enabled = bool(hc.get("safebrowsing_enabled", False))
            ss = hc.get("safe_search") or {}
            safe_search_enabled = bool(ss.get("enabled", False)) if isinstance(ss, dict) else False
            use_global_blocked = bool(hc.get("use_global_blocked_services", True))
            blocked_services = list(hc.get("blocked_services") or [])

            # If AdGuard rejected 172.16.0.0/12 CIDR and fallback gateways are all present, treat Docker as covered
            docker_fallback_covered = all(_id_covered_by(gw, current_ids) for gw in DOCKER_FALLBACK_GATEWAYS)
            missing_ids = [
                eid
                for eid in expected_ids
                if not _id_covered_by(eid, current_ids)
                and not (eid == DOCKER_CIDR and docker_fallback_covered)
            ]

            issues: list[str] = []
            if use_global_settings:
                issues.append("AdGuard Homelab client still inherits global settings (use_global_settings is enabled)")
            if filtering_enabled:
                issues.append("AdGuard filtering is enabled on the Homelab client")
            if parental_enabled:
                issues.append("Parental/adult filter is enabled on the Homelab client")
            if safebrowsing_enabled:
                issues.append("Safe browsing is enabled on the Homelab client")
            if safe_search_enabled:
                issues.append("Safe Search is enabled on the Homelab client")
            if use_global_blocked:
                issues.append("Homelab client still inherits global blocked services")
            if blocked_services:
                issues.append(f"Homelab client has {len(blocked_services)} blocked service(s)")
            if missing_ids:
                issues.append(f"Missing protected IPs: {', '.join(missing_ids)}")

            return {
                "adguard_connected": True,
                "protected": len(issues) == 0,
                "client_name": str(hc.get("name") or "Homelab"),
                "current_ids": current_ids,
                "expected_ids": expected_ids,
                "missing_ids": missing_ids,
                "issues": issues,
                "use_global_settings": use_global_settings,
                "filtering_enabled": filtering_enabled,
                "use_global_blocked_services": use_global_blocked,
                "custom_ips": custom_ips,
            }
    except Exception:
        return empty


async def ensure_homelab_exemption(custom_ips: Optional[str] = None) -> dict[str, Any]:
    db = await get_db()
    if custom_ips is not None:
        valid_extra, invalid_extra = _parse_extra_ip_tokens(custom_ips)
        if invalid_extra:
            return {
                "ok": False,
                "validation_error": True,
                "message": f"Invalid IP or CIDR entry: {', '.join(invalid_extra)}",
            }
        normalized_csv = ", ".join(valid_extra)
        await set_setting(db, "homelab_exempt_ips", normalized_csv)
    else:
        normalized_csv = await get_setting(db, "homelab_exempt_ips", "")

    url, auth = await _get_adguard_cfg(db)
    if not url:
        return {"ok": False, "message": "AdGuard Home URL is not configured"}

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(f"{url}/control/clients", auth=auth)
            if r.status_code != 200:
                return {"ok": False, "message": f"AdGuard clients HTTP {r.status_code}"}
            clients = r.json().get("clients") or []
            existing = _find_homelab_client(clients)

            async def _push(include_cidr: bool) -> httpx.Response:
                expected = get_expected_homelab_ids(normalized_csv, include_docker_cidr=include_cidr)
                merged_ids: list[str] = []
                if existing is not None:
                    for x in existing.get("ids") or []:
                        sx = str(x).strip()
                        if sx and sx not in merged_ids:
                            merged_ids.append(sx)
                for x in expected:
                    if x not in merged_ids:
                        merged_ids.append(x)

                if existing is not None:
                    data = dict(existing)
                    data["ids"] = merged_ids
                    data["use_global_settings"] = False
                    data["filtering_enabled"] = False
                    data["parental_enabled"] = False
                    data["safebrowsing_enabled"] = False
                    data["safe_search"] = dict(_HOMELAB_SAFE_SEARCH_OFF)
                    data["use_global_blocked_services"] = False
                    data["blocked_services"] = []
                    return await client.post(
                        f"{url}/control/clients/update",
                        json={"name": existing["name"], "data": data},
                        auth=auth,
                    )

                payload = {
                    "name": "Homelab",
                    "ids": merged_ids,
                    "use_global_settings": False,
                    "filtering_enabled": False,
                    "parental_enabled": False,
                    "safebrowsing_enabled": False,
                    "safe_search": dict(_HOMELAB_SAFE_SEARCH_OFF),
                    "use_global_blocked_services": False,
                    "blocked_services": [],
                    "tags": [],
                    "upstreams": [],
                }
                return await client.post(f"{url}/control/clients/add", json=payload, auth=auth)

            ur = await _push(include_cidr=True)
            if ur.status_code == 400:
                logger.info("AdGuard rejected CIDR in Homelab client ids (%s); retrying with bridge gateways", ur.text[:120])
                ur = await _push(include_cidr=False)
            if ur.status_code != 200:
                return {"ok": False, "message": f"AdGuard Homelab client update HTTP {ur.status_code}: {ur.text[:120]}"}

        status = await get_homelab_exemption_status()
        return {"ok": True, "status": status}
    except Exception as exc:
        return {"ok": False, "message": f"AdGuard request failed: {exc.__class__.__name__}"}


async def adguard_loop() -> None:
    await asyncio.sleep(3)
    try:
        db = await get_db()
        if await get_setting(db, "homelab_exempt_enabled", "1") != "0":
            res = await ensure_homelab_exemption()
            if res.get("ok"):
                logger.info("Homelab & Docker DNS exemption verified (protected=%s)", res["status"].get("protected"))
            else:
                logger.warning("Homelab exemption startup check skipped: %s", res.get("message"))
    except Exception as exc:
        logger.debug("Homelab exemption startup check error: %s", exc)
    async with httpx.AsyncClient(timeout=6.0) as client:
        while True:
            try:
                await _poll_once(client)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("AdGuard poll error: %s", exc)
            await asyncio.sleep(max(2, settings.adguard_poll_sec))
