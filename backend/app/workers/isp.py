from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import time
from typing import Any, Optional

import httpx

from ..config import settings
from ..db import get_db, get_setting
from .alerts import alert_manager
from .bandwidth import MiWiFiClient

logger = logging.getLogger("netmon.isp")

ASN_RE = re.compile(r"^(AS\d+)\s+(.+)$")


def _parse_asn_org(raw: str) -> tuple[str, str]:
    s = (raw or "").strip()
    m = ASN_RE.match(s)
    if m:
        return m.group(1), m.group(2).strip()
    return "", s


def _is_private_or_cgnat(ip_str: str) -> bool:
    if not ip_str:
        return False
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if addr.is_private or addr.is_loopback or addr.is_link_local:
        return True
    if isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.ip_network("100.64.0.0/10"):
        return True
    return False


class IspMonitor:
    """Tracks assigned ISP/WAN IP, ISP name/ASN, CGNAT state, and connection session duration."""

    def __init__(self) -> None:
        self._client = MiWiFiClient()
        self._last_public_fetch: float = 0.0
        self._last_router_uptime: Optional[int] = None
        self._lock = asyncio.Lock()
        self._state: dict[str, Any] = {
            "isp_name": "",
            "asn": "",
            "public_ip": "",
            "wan_ip": "",
            "wan_type": "",
            "ipv6_addr": "",
            "is_cgnat": False,
            "city": "",
            "country": "",
            "link_up": False,
            "router_uptime_sec": 0,
            "connected_since": None,
            "uptime_source": "tracked",
            "last_checked": None,
            "error": "",
        }

    def snapshot(self) -> dict[str, Any]:
        now = int(time.time())
        connected_since = self._state.get("connected_since")
        uptime_sec = max(0, now - int(connected_since)) if connected_since else 0
        return {
            **self._state,
            "session_uptime_sec": uptime_sec,
        }

    async def _fetch_router_wan(self, http: httpx.AsyncClient, url: str, password: str) -> Optional[dict[str, Any]]:
        if not url or not password:
            return None
        try:
            if not self._client.token or self._client.base_url != url.strip().rstrip("/"):
                ok, _, _ = await self._client.login(http, url, password)
                if not ok:
                    return None
            wan_resp = await self._client._get_api(http, "xqnetwork/wan_info")
            if wan_resp is None:
                ok, _, _ = await self._client.login(http, url, password)
                if not ok:
                    return None
                wan_resp = await self._client._get_api(http, "xqnetwork/wan_info")
            if not wan_resp:
                return None

            info = wan_resp.get("info") or {}
            details = info.get("details") or {}
            ipv6_info = info.get("ipv6_info") or {}
            ip6_list = ipv6_info.get("ip6addr") or []
            ipv6_addr = str(ip6_list[0]).split("/")[0] if ip6_list else ""

            wan_type = str(details.get("wanType") or "").lower()
            link_up = bool(int(info.get("link") or 0) == 1)
            uptime_sec = max(0, int(info.get("uptime") or 0))
            wan_ip = ""

            # Only extract IP/status from pppoe_status — never touch username/password
            if wan_type == "pppoe":
                pppoe = await self._client._get_api(http, "xqnetwork/pppoe_status")
                if pppoe:
                    ip_obj = pppoe.get("ip") or {}
                    wan_ip = str(ip_obj.get("address") or "").strip()
                    if pppoe.get("status") == 2:
                        link_up = True
            else:
                ip_arr = info.get("ipv4") or []
                if isinstance(ip_arr, list) and ip_arr:
                    first = ip_arr[0]
                    if isinstance(first, dict):
                        wan_ip = str(first.get("ip") or "").strip()

            return {
                "wan_type": wan_type,
                "link_up": link_up,
                "router_uptime_sec": uptime_sec,
                "wan_ip": wan_ip,
                "ipv6_addr": ipv6_addr,
            }
        except Exception as exc:
            logger.debug("Router WAN fetch failed: %s", exc.__class__.__name__)
            return None

    async def _fetch_public_isp(self, http: httpx.AsyncClient) -> Optional[dict[str, str]]:
        # Primary: ipinfo.io
        try:
            r = await http.get("https://ipinfo.io/json")
            if r.status_code == 200:
                d = r.json()
                ip = str(d.get("ip") or "").strip()
                if ip:
                    asn, isp_name = _parse_asn_org(str(d.get("org") or ""))
                    return {
                        "public_ip": ip,
                        "asn": asn,
                        "isp_name": isp_name or "Unknown ISP",
                        "city": str(d.get("city") or "").strip(),
                        "country": str(d.get("country") or "").strip(),
                    }
        except Exception:
            pass

        # Fallback 1: ip-api.com
        try:
            r = await http.get("http://ip-api.com/json/?fields=status,query,isp,org,as,city,countryCode")
            if r.status_code == 200:
                d = r.json()
                if d.get("status") == "success" and d.get("query"):
                    asn, as_name = _parse_asn_org(str(d.get("as") or ""))
                    isp_name = as_name or str(d.get("org") or "").strip() or str(d.get("isp") or "").strip()
                    return {
                        "public_ip": str(d["query"]).strip(),
                        "asn": asn,
                        "isp_name": isp_name or "Unknown ISP",
                        "city": str(d.get("city") or "").strip(),
                        "country": str(d.get("countryCode") or "").strip(),
                    }
        except Exception:
            pass

        # Fallback 2: ipwho.is
        try:
            r = await http.get("https://ipwho.is/")
            if r.status_code == 200:
                d = r.json()
                if d.get("success") and d.get("ip"):
                    conn = d.get("connection") or {}
                    asn = f"AS{conn['asn']}" if conn.get("asn") else ""
                    isp_name = str(conn.get("isp") or conn.get("org") or "").strip()
                    return {
                        "public_ip": str(d["ip"]).strip(),
                        "asn": asn,
                        "isp_name": isp_name or "Unknown ISP",
                        "city": str(d.get("city") or "").strip(),
                        "country": str(d.get("country_code") or "").strip(),
                    }
        except Exception:
            pass

        return None

    async def _update_session_db(self, now: int, connected_since: int) -> None:
        db = await get_db()
        isp_name = self._state["isp_name"] or "Unknown ISP"
        asn = self._state["asn"]
        public_ip = self._state["public_ip"]
        if not public_ip:
            return

        async with db.execute(
            "SELECT * FROM isp_sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
        ) as cur:
            open_row = await cur.fetchone()

        if open_row is None:
            await db.execute(
                """
                INSERT INTO isp_sessions (
                    isp_name, asn, public_ip, wan_ip, wan_type, city, country, started_at, last_seen
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    isp_name,
                    asn,
                    public_ip,
                    self._state["wan_ip"],
                    self._state["wan_type"],
                    self._state["city"],
                    self._state["country"],
                    connected_since,
                    now,
                ),
            )
            await db.commit()
            return

        isp_changed = (open_row["isp_name"] != isp_name) or (
            bool(asn) and bool(open_row["asn"]) and open_row["asn"] != asn
        )
        ip_changed = open_row["public_ip"] != public_ip

        if isp_changed or ip_changed:
            await db.execute("UPDATE isp_sessions SET ended_at = ?, last_seen = ? WHERE id = ?", (now, now, open_row["id"]))
            await db.execute(
                """
                INSERT INTO isp_sessions (
                    isp_name, asn, public_ip, wan_ip, wan_type, city, country, started_at, last_seen
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    isp_name,
                    asn,
                    public_ip,
                    self._state["wan_ip"],
                    self._state["wan_type"],
                    self._state["city"],
                    self._state["country"],
                    connected_since,
                    now,
                ),
            )
            await db.commit()
            if isp_changed:
                await alert_manager.emit_event(
                    db,
                    severity="info",
                    source="isp",
                    title=f"ISP changed to {isp_name}",
                    detail=f"Previous: {open_row['isp_name']} ({open_row['public_ip']}) -> Current: {isp_name} ({public_ip})",
                )
            else:
                await alert_manager.emit_event(
                    db,
                    severity="info",
                    source="isp",
                    title=f"Public IP changed to {public_ip}",
                    detail=f"{isp_name} rotated IP from {open_row['public_ip']} to {public_ip}",
                )
        else:
            # Keep started_at synced with accurate router uptime when available
            new_started = connected_since if self._state["uptime_source"] == "router" else open_row["started_at"]
            await db.execute(
                """
                UPDATE isp_sessions
                SET wan_ip = ?, wan_type = ?, city = ?, country = ?, started_at = ?, last_seen = ?
                WHERE id = ?
                """,
                (
                    self._state["wan_ip"],
                    self._state["wan_type"],
                    self._state["city"],
                    self._state["country"],
                    new_started,
                    now,
                    open_row["id"],
                ),
            )
            await db.commit()

    async def poll_once(self, force_public: bool = False) -> dict[str, Any]:
        async with self._lock:
            now = int(time.time())
            db = await get_db()
            router_url = (await get_setting(db, "router_url", settings.router_url)).strip().rstrip("/")
            router_password = await get_setting(db, "router_password", settings.router_password)

            async with httpx.AsyncClient(timeout=5.0) as http:
                wan = await self._fetch_router_wan(http, router_url, router_password)

                reconnected = False
                if wan is not None:
                    cur_up = wan["router_uptime_sec"]
                    if self._last_router_uptime is not None and cur_up < self._last_router_uptime:
                        reconnected = True
                    self._last_router_uptime = cur_up
                    self._state["wan_type"] = wan["wan_type"]
                    self._state["link_up"] = wan["link_up"]
                    self._state["router_uptime_sec"] = cur_up
                    self._state["wan_ip"] = wan["wan_ip"]
                    self._state["ipv6_addr"] = wan["ipv6_addr"]
                    if cur_up > 0:
                        self._state["connected_since"] = now - cur_up
                        self._state["uptime_source"] = "router"

                need_public = (
                    force_public
                    or reconnected
                    or not self._state["public_ip"]
                    or (time.monotonic() - self._last_public_fetch) >= 300
                )
                if need_public:
                    self._last_public_fetch = time.monotonic()
                    pub = await self._fetch_public_isp(http)
                    if pub:
                        self._state.update(pub)
                        self._state["error"] = ""
                        if wan is None:
                            self._state["link_up"] = True
                    elif not self._state["public_ip"]:
                        self._state["error"] = "Public IP/ISP lookup temporarily unavailable"

            # Fallback connected_since if router uptime wasn't available
            if not self._state.get("connected_since"):
                async with db.execute(
                    "SELECT started_at FROM isp_sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
                ) as cur:
                    row = await cur.fetchone()
                self._state["connected_since"] = int(row["started_at"]) if row else now
                self._state["uptime_source"] = "tracked"

            wan_ip = self._state.get("wan_ip") or ""
            pub_ip = self._state.get("public_ip") or ""
            self._state["is_cgnat"] = bool(wan_ip and pub_ip and wan_ip != pub_ip and _is_private_or_cgnat(wan_ip))
            self._state["last_checked"] = now

            if pub_ip:
                await self._update_session_db(now, int(self._state["connected_since"]))

            return self.snapshot()

    async def get_history(self, limit: int = 10) -> list[dict[str, Any]]:
        db = await get_db()
        async with db.execute(
            "SELECT id, isp_name, asn, public_ip, wan_ip, wan_type, city, country, started_at, last_seen, ended_at FROM isp_sessions ORDER BY started_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


isp_monitor = IspMonitor()


def get_isp_snapshot() -> dict[str, Any]:
    return isp_monitor.snapshot()


async def refresh_isp_now() -> dict[str, Any]:
    return await isp_monitor.poll_once(force_public=True)


async def isp_loop() -> None:
    await asyncio.sleep(2.5)
    while True:
        try:
            await isp_monitor.poll_once(force_public=False)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("ISP loop error: %s", exc)
        await asyncio.sleep(30)
