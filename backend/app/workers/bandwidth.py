from __future__ import annotations

import asyncio
import collections
import hashlib
import logging
import random
import re
import time
from typing import Any, Optional

import aiosqlite
import httpx

from ..config import settings
from ..db import get_db, get_setting
from ..ws_manager import hub
from .adguard import get_adguard_status
from .alerts import alert_manager

logger = logging.getLogger("netmon.bandwidth")

MIWIFI_KEY = "a2ffa5c9be07488bbb04a3a47d3c5f6a"


IGNORED_ROUTER_NAMES = {"wlan0", "eth0", "unknown", "*", "none", "null"}
HEX12_RE = re.compile(r"^[0-9a-f]{12}$")
MAC_RE = re.compile(r"^([0-9a-f]{2}[:\-]){5}[0-9a-f]{2}$")


def _clean_router_name(name: Any, mac: str = "") -> str:
    raw = str(name or "").strip()
    if len(raw) < 2:
        return ""
    low = raw.lower()
    if low in IGNORED_ROUTER_NAMES:
        return ""
    norm_raw = re.sub(r"[:\-]", "", low)
    norm_mac = re.sub(r"[:\-]", "", (mac or "").lower())
    if norm_mac and norm_raw == norm_mac:
        return ""
    if HEX12_RE.match(norm_raw) or MAC_RE.match(low):
        return ""
    return raw[:80]


def _safe_int(val: Any) -> int:
    try:
        return max(0, int(float(val or 0)))
    except Exception:
        return 0


def _read_self_mac(iface: str) -> str:
    try:
        with open(f"/sys/class/net/{iface}/address", "r", encoding="utf-8") as f:
            mac = f.read().strip().lower()
            if mac:
                return mac
    except Exception:
        pass
    return "00:00:00:00:00:00"


def _read_proc_net_dev(iface: str) -> Optional[tuple[int, int]]:
    try:
        with open("/proc/net/dev", "r", encoding="utf-8") as f:
            lines = f.readlines()[2:]
        for line in lines:
            if ":" not in line:
                continue
            name, rest = line.split(":", 1)
            if name.strip() == iface:
                parts = rest.split()
                if len(parts) >= 9:
                    rx_bytes = int(parts[0])
                    tx_bytes = int(parts[8])
                    return rx_bytes, tx_bytes
    except Exception:
        pass
    return None


def _build_nonce(mac: str) -> str:
    return f"0_{mac}_{int(time.time())}_{random.randint(1000, 9999)}"


def _hash_miwifi_password(password: str, nonce: str) -> str:
    inner = hashlib.sha1((password + MIWIFI_KEY).encode("utf-8")).hexdigest()
    return hashlib.sha1((nonce + inner).encode("utf-8")).hexdigest()


class MiWiFiClient:
    """Client for Xiaomi MiWiFi LuCI API (verified on RA67 ROM 1.0.105 SHA-1 mode)."""

    def __init__(self) -> None:
        self.token: Optional[str] = None
        self.base_url: str = ""
        self.self_mac: str = _read_self_mac(settings.lan_interface)

    def clear_token(self) -> None:
        self.token = None

    async def login(self, client: httpx.AsyncClient, url: str, password: str) -> tuple[bool, str, str]:
        base = url.strip().rstrip("/")
        if not base or not password:
            return False, "unconfigured", "Router URL or password is missing"
        self.base_url = base
        nonce = _build_nonce(self.self_mac)
        hashed = _hash_miwifi_password(password, nonce)
        try:
            resp = await client.post(
                f"{base}/cgi-bin/luci/api/xqsystem/login",
                data={
                    "username": "admin",
                    "password": hashed,
                    "logtype": "2",
                    "nonce": nonce,
                },
            )
            data = resp.json()
            code = int(data.get("code", -1))
            if code == 0 and data.get("token"):
                self.token = str(data["token"])
                return True, "connected", "Connected to Xiaomi router"
            msg = str(data.get("msg") or f"Login rejected (code {code})")
            return False, "auth_required", msg
        except Exception as exc:
            return False, "unreachable", f"Cannot reach router: {exc.__class__.__name__}"

    async def _get_api(self, client: httpx.AsyncClient, path: str) -> Optional[dict[str, Any]]:
        if not self.token or not self.base_url:
            return None
        resp = await client.get(f"{self.base_url}/cgi-bin/luci/;stok={self.token}/api/{path}")
        if resp.status_code in (401, 403):
            self.token = None
            return None
        data = resp.json()
        code = int(data.get("code", 0))
        if code in (401, 403):
            self.token = None
            return None
        if code != 0:
            return None
        return data

    async def fetch_status(self, client: httpx.AsyncClient, url: str, password: str) -> tuple[Optional[dict[str, Any]], str, str]:
        if not self.token or self.base_url != url.strip().rstrip("/"):
            ok, st, msg = await self.login(client, url, password)
            if not ok:
                return None, st, msg
        try:
            data = await self._get_api(client, "misystem/status")
            if data is None:
                # Token may have expired; retry login once
                ok, st, msg = await self.login(client, url, password)
                if not ok:
                    return None, st, msg
                data = await self._get_api(client, "misystem/status")
                if data is None:
                    return None, "error", "Router returned unexpected status response"
            return data, "connected", "Connected"
        except Exception as exc:
            return None, "unreachable", f"Router poll error: {exc.__class__.__name__}"

    async def fetch_wifi_signals(self, client: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
        if not self.token or not self.base_url:
            return {}
        try:
            data = await self._get_api(client, "xqnetwork/wifi_connect_devices")
            if not data:
                return {}
            out: dict[str, dict[str, Any]] = {}
            for item in data.get("list") or []:
                mac = str(item.get("mac") or "").lower().strip()
                if not mac:
                    continue
                wifi_idx = int(item.get("wifiIndex") or 0)
                sig = item.get("signal")
                sig_val: Optional[int] = None
                if sig is not None:
                    try:
                        sig_val = max(0, min(100, int(sig)))
                    except Exception:
                        sig_val = None
                out[mac] = {"wifi_index": wifi_idx, "signal": sig_val}
            return out
        except Exception:
            return {}

    async def set_mac_wan(
        self,
        client: httpx.AsyncClient,
        url: str,
        password: str,
        mac: str,
        allow: bool,
    ) -> tuple[bool, str]:
        if not self.token or self.base_url != url.strip().rstrip("/"):
            ok, _, msg = await self.login(client, url, password)
            if not ok:
                return False, msg
        mac_up = mac.strip().upper()
        wan_flag = "1" if allow else "0"
        try:
            resp = await client.get(
                f"{self.base_url}/cgi-bin/luci/;stok={self.token}/api/xqsystem/set_mac_filter",
                params={"mac": mac_up, "wan": wan_flag},
            )
            data = resp.json()
            code = int(data.get("code", -1))
            if code in (401, 403):
                ok, _, msg = await self.login(client, url, password)
                if not ok:
                    return False, msg
                resp = await client.get(
                    f"{self.base_url}/cgi-bin/luci/;stok={self.token}/api/xqsystem/set_mac_filter",
                    params={"mac": mac_up, "wan": wan_flag},
                )
                data = resp.json()
                code = int(data.get("code", -1))
            if code == 0:
                return True, "Internet resumed" if allow else "Internet paused"
            return False, str(data.get("msg") or f"Router returned code {code}")
        except Exception as exc:
            return False, f"Router request failed: {exc.__class__.__name__}"

    async def fetch_devicelist(self, client: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
        if not self.token or not self.base_url:
            return {}
        try:
            data = await self._get_api(client, "misystem/devicelist")
            if not data:
                return {}
            wifi_map = await self.fetch_wifi_signals(client)
            out: dict[str, dict[str, Any]] = {}
            for item in data.get("list") or []:
                mac = str(item.get("mac") or "").lower().strip()
                if not mac:
                    continue
                ip = ""
                ips = item.get("ip") or []
                if isinstance(ips, list) and ips:
                    first = ips[0]
                    ip = str(first.get("ip") if isinstance(first, dict) else first or "")
                elif isinstance(ips, str):
                    ip = ips
                name = _clean_router_name(item.get("name"), mac) or _clean_router_name(item.get("oname"), mac)
                try:
                    type_code = int(item.get("type") or 0)
                except Exception:
                    type_code = 0
                w_info = wifi_map.get(mac) or {}
                w_idx = int(w_info.get("wifi_index") or 0)
                if w_idx == 1 or type_code == 1:
                    conn_type = "wifi_2g"
                elif w_idx == 2 or type_code == 2:
                    conn_type = "wifi_5g"
                elif w_idx == 3 or type_code == 3:
                    conn_type = "wifi_guest"
                else:
                    conn_type = "ethernet"
                auth_obj = item.get("authority") or {}
                wan_allowed = bool(int(auth_obj.get("wan", 1)) != 0) if isinstance(auth_obj, dict) else True
                out[mac] = {
                    "ip": ip,
                    "name": name,
                    "conn_type": conn_type,
                    "signal": w_info.get("signal"),
                    "wan_allowed": wan_allowed,
                }
            return out
        except Exception:
            return {}


class BandwidthMonitor:
    def __init__(self) -> None:
        self._client = MiWiFiClient()
        self._ring: collections.deque[dict[str, Any]] = collections.deque(maxlen=180)
        self._source: str = "host_interface"
        self._router_status: dict[str, Any] = {
            "state": "unconfigured",
            "message": "Router password not configured — showing server interface traffic",
            "url": "",
            "last_success": None,
        }
        self._auth_backoff_until: float = 0.0
        self._last_devicelist_ts: float = 0.0
        self._router_devicelist: dict[str, dict[str, Any]] = {}
        self._last_db_devices_ts: float = 0.0
        self._db_devices_by_mac: dict[str, dict[str, str]] = {}
        self._db_devices_by_ip: dict[str, dict[str, str]] = {}

        # Alert & DNS bypass state
        self._last_bw_alert_check_ts: float = 0.0
        self._last_bypass_check_ts: float = 0.0
        self._quota_alerted: set[tuple[str, str]] = set()
        self._high_speed_since: dict[str, float] = {}
        self._speed_alert_cooldown: dict[str, float] = {}
        self._bypass_strikes: dict[str, int] = {}
        self._bypass_alert_cooldown: dict[str, float] = {}
        self._dns_bypass_map: dict[str, dict[str, Any]] = {}
        self._recent_bytes_15m: dict[str, list[tuple[int, int]]] = {}

        # Counter state for delta tracking
        self._prev_wan_counters: Optional[tuple[int, int]] = None
        self._prev_host_counters: Optional[tuple[int, int, float]] = None
        self._prev_dev_counters: dict[str, tuple[int, int]] = {}
        self._pending_wan_delta: list[int] = [0, 0]
        self._pending_dev_deltas: dict[str, dict[str, Any]] = {}
        self._last_flush_ts: float = 0.0

        # Live snapshot served to /api/bandwidth and /api/overview
        self._latest_network: dict[str, Any] = {
            "down_bps": 0,
            "up_bps": 0,
            "capacity_mbps": settings.wan_capacity_mbps,
            "router_down_bytes": 0,
            "router_up_bytes": 0,
            "today_down_bytes": 0,
            "today_up_bytes": 0,
        }
        self._latest_devices: list[dict[str, Any]] = []
        self._last_24h_refresh_ts: float = 0.0
        self._dev_24h_map: dict[str, tuple[int, int]] = {}
        self._today_wan_totals: tuple[int, int] = (0, 0)

    def invalidate_session(self) -> None:
        self._client.clear_token()
        self._auth_backoff_until = 0.0
        self._prev_wan_counters = None
        self._prev_dev_counters.clear()

    def get_router_status(self) -> dict[str, Any]:
        return dict(self._router_status)

    def get_router_device_meta(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self._router_devicelist.items()}

    def get_dns_bypass_map(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self._dns_bypass_map.items()}

    def get_ring_series(self) -> list[dict[str, Any]]:
        return list(self._ring)

    def get_live_snapshot(self) -> dict[str, Any]:
        return {
            "source": self._source,
            "router_status": dict(self._router_status),
            "network": dict(self._latest_network),
            "devices": list(self._latest_devices),
        }

    def get_pending_deltas(self) -> tuple[tuple[int, int], dict[str, dict[str, Any]]]:
        wan = (int(self._pending_wan_delta[0]), int(self._pending_wan_delta[1]))
        devs = {k: dict(v) for k, v in self._pending_dev_deltas.items()}
        return wan, devs

    def get_overview_summary(self) -> dict[str, Any]:
        n = self._latest_network
        return {
            "source": self._source,
            "router_status": dict(self._router_status),
            "down_bps": n["down_bps"],
            "up_bps": n["up_bps"],
            "capacity_mbps": n["capacity_mbps"],
            "today_total_bytes": n["today_down_bytes"] + n["today_up_bytes"],
            "router_total_bytes": n["router_down_bytes"] + n["router_up_bytes"],
        }

    async def _refresh_db_lookups(self, db: aiosqlite.Connection) -> None:
        now = time.monotonic()
        if now - self._last_db_devices_ts >= 20:
            self._last_db_devices_ts = now
            async with db.execute("SELECT ip, mac, custom_name, hostname, vendor FROM devices") as cur:
                by_mac: dict[str, dict[str, str]] = {}
                by_ip: dict[str, dict[str, str]] = {}
                for r in await cur.fetchall():
                    info = {
                        "ip": r["ip"] or "",
                        "mac": (r["mac"] or "").lower(),
                        "name": r["custom_name"] or r["hostname"] or "",
                        "vendor": r["vendor"] or "",
                    }
                    if info["mac"]:
                        by_mac[info["mac"]] = info
                    if info["ip"]:
                        by_ip[info["ip"]] = info
                self._db_devices_by_mac = by_mac
                self._db_devices_by_ip = by_ip

        if now - self._last_24h_refresh_ts >= 15:
            self._last_24h_refresh_ts = now
            since_24h = int(time.time()) - 86400
            async with db.execute(
                """
                SELECT mac, COALESCE(SUM(down_bytes), 0) AS d, COALESCE(SUM(up_bytes), 0) AS u
                FROM device_bandwidth_hourly
                WHERE hour_ts >= ?
                GROUP BY mac
                """,
                (since_24h,),
            ) as cur:
                self._dev_24h_map = {r["mac"]: (int(r["d"]), int(r["u"])) for r in await cur.fetchall()}

            async with db.execute(
                """
                SELECT COALESCE(SUM(down_delta_bytes), 0) AS d, COALESCE(SUM(up_delta_bytes), 0) AS u
                FROM bandwidth_samples
                WHERE ts >= ?
                """,
                (since_24h,),
            ) as cur:
                row = await cur.fetchone()
                self._today_wan_totals = (int(row["d"]), int(row["u"]))

    async def _flush_to_db(self, db: aiosqlite.Connection, now: int) -> None:
        if time.monotonic() - self._last_flush_ts < 15:
            return
        self._last_flush_ts = time.monotonic()

        n = self._latest_network
        d_delta, u_delta = self._pending_wan_delta
        self._pending_wan_delta = [0, 0]

        await db.execute(
            """
            INSERT INTO bandwidth_samples (
                ts, down_bps, up_bps, down_delta_bytes, up_delta_bytes,
                total_down_bytes, total_up_bytes, source
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                int(n["down_bps"]),
                int(n["up_bps"]),
                int(d_delta),
                int(u_delta),
                int(n["router_down_bytes"]),
                int(n["router_up_bytes"]),
                self._source,
            ),
        )

        hour_ts = (now // 3600) * 3600
        await db.execute(
            """
            INSERT INTO bandwidth_hourly (hour_ts, down_bytes, up_bytes, peak_down_bps, peak_up_bps, samples)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT(hour_ts) DO UPDATE SET
                down_bytes = bandwidth_hourly.down_bytes + excluded.down_bytes,
                up_bytes = bandwidth_hourly.up_bytes + excluded.up_bytes,
                peak_down_bps = MAX(bandwidth_hourly.peak_down_bps, excluded.peak_down_bps),
                peak_up_bps = MAX(bandwidth_hourly.peak_up_bps, excluded.peak_up_bps),
                samples = bandwidth_hourly.samples + 1
            """,
            (hour_ts, int(d_delta), int(u_delta), int(n["down_bps"]), int(n["up_bps"])),
        )

        if self._pending_dev_deltas:
            rows = []
            for mac, info in self._pending_dev_deltas.items():
                if info["down"] <= 0 and info["up"] <= 0:
                    continue
                rows.append((hour_ts, mac, info["ip"], info["name"], int(info["down"]), int(info["up"])))
            if rows:
                await db.executemany(
                    """
                    INSERT INTO device_bandwidth_hourly (hour_ts, mac, ip, name, down_bytes, up_bytes)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(hour_ts, mac) DO UPDATE SET
                        ip = CASE WHEN excluded.ip != '' THEN excluded.ip ELSE device_bandwidth_hourly.ip END,
                        name = CASE WHEN excluded.name != '' THEN excluded.name ELSE device_bandwidth_hourly.name END,
                        down_bytes = device_bandwidth_hourly.down_bytes + excluded.down_bytes,
                        up_bytes = device_bandwidth_hourly.up_bytes + excluded.up_bytes
                    """,
                    rows,
                )
            self._pending_dev_deltas.clear()

        await db.commit()

    def _poll_host_fallback(self, now: int, capacity_mbps: int) -> None:
        iface = settings.lan_interface
        pair = _read_proc_net_dev(iface)
        mono = time.monotonic()
        if not pair:
            return
        rx, tx = pair
        down_bps = 0
        up_bps = 0
        d_delta = 0
        u_delta = 0
        if self._prev_host_counters is not None:
            prx, ptx, pmono = self._prev_host_counters
            dt = max(0.25, mono - pmono)
            d_delta = max(0, rx - prx)
            u_delta = max(0, tx - ptx)
            down_bps = int(d_delta / dt)
            up_bps = int(u_delta / dt)
        self._prev_host_counters = (rx, tx, mono)
        self._pending_wan_delta[0] += d_delta
        self._pending_wan_delta[1] += u_delta

        self_mac = self._client.self_mac
        entry = self._pending_dev_deltas.setdefault(
            self_mac, {"ip": "", "name": f"Homelab Server ({iface})", "down": 0, "up": 0}
        )
        entry["down"] += d_delta
        entry["up"] += u_delta

        today_d = self._today_wan_totals[0] + self._pending_wan_delta[0]
        today_u = self._today_wan_totals[1] + self._pending_wan_delta[1]
        dev_hist_d, dev_hist_u = self._dev_24h_map.get(self_mac, (0, 0))
        dev_today_d = dev_hist_d + entry["down"]
        dev_today_u = dev_hist_u + entry["up"]

        self._source = "host_interface"
        self._latest_network = {
            "down_bps": down_bps,
            "up_bps": up_bps,
            "capacity_mbps": capacity_mbps,
            "router_down_bytes": rx,
            "router_up_bytes": tx,
            "today_down_bytes": today_d,
            "today_up_bytes": today_u,
        }
        self._latest_devices = [
            {
                "mac": self_mac,
                "ip": self._db_devices_by_mac.get(self_mac, {}).get("ip", ""),
                "name": f"Homelab Server ({iface})",
                "down_bps": down_bps,
                "up_bps": up_bps,
                "router_down_bytes": rx,
                "router_up_bytes": tx,
                "today_down_bytes": dev_today_d,
                "today_up_bytes": dev_today_u,
                "total_bytes": rx + tx,
                "share_pct": 100.0,
                "online": True,
            }
        ]
        self._ring.append({"ts": now, "down_bps": down_bps, "up_bps": up_bps})

    async def sync_router_names_to_db(
        self,
        db: aiosqlite.Connection,
        router_names: dict[str, dict[str, str]],
    ) -> list[dict[str, str]]:
        """Persist meaningful router device names into devices.hostname without overwriting custom_name."""
        now = int(time.time())
        updated: list[dict[str, str]] = []
        changed = False

        for mac, info in router_names.items():
            mac_l = (mac or "").lower().strip()
            ip = (info.get("ip") or "").strip()
            name = _clean_router_name(info.get("name"), mac_l)
            if not name:
                continue

            row = None
            if mac_l:
                async with db.execute(
                    "SELECT id, hostname, custom_name, ip FROM devices WHERE LOWER(mac) = ? LIMIT 1",
                    (mac_l,),
                ) as cur:
                    row = await cur.fetchone()
            if row is None and ip:
                async with db.execute(
                    "SELECT id, hostname, custom_name, ip FROM devices WHERE ip = ? LIMIT 1",
                    (ip,),
                ) as cur:
                    row = await cur.fetchone()

            if row is not None:
                if row["hostname"] != name:
                    await db.execute(
                        "UPDATE devices SET hostname = ? WHERE id = ?",
                        (name, row["id"]),
                    )
                    changed = True
                updated.append({"mac": mac_l, "ip": row["ip"] or ip, "name": name})
            elif ip:
                await db.execute(
                    """
                    INSERT OR IGNORE INTO devices (
                        ip, mac, hostname, vendor, custom_name, icon, tag,
                        is_known, is_online, missed_scans, first_seen, last_seen
                    )
                    VALUES (?, ?, ?, '', '', 'device', 'Unknown', 1, 1, 0, ?, ?)
                    """,
                    (ip, mac_l, name, now, now),
                )
                changed = True
                updated.append({"mac": mac_l, "ip": ip, "name": name})

        if changed:
            await db.commit()
            self._last_db_devices_ts = 0.0
        return updated

    async def _poll_miwifi(
        self,
        client: httpx.AsyncClient,
        db: aiosqlite.Connection,
        router_url: str,
        router_password: str,
        capacity_mbps: int,
        now: int,
    ) -> bool:
        data, state, msg = await self._client.fetch_status(client, router_url, router_password)
        self._router_status = {
            "state": state,
            "message": msg,
            "url": router_url,
            "last_success": now if state == "connected" else self._router_status.get("last_success"),
        }
        if not data:
            if state == "auth_required":
                self._auth_backoff_until = time.monotonic() + 60.0
            return False

        raw_devs = data.get("dev") or []

        # Periodically enrich MAC -> IP/name from devicelist and sync into SQLite devices
        do_sync = (time.monotonic() - self._last_devicelist_ts) >= 30 or self._last_devicelist_ts == 0.0
        if do_sync:
            self._last_devicelist_ts = time.monotonic()
            dl = await self._client.fetch_devicelist(client)
            if dl:
                self._router_devicelist = dl
            combined_names: dict[str, dict[str, str]] = {}
            for m, info in self._router_devicelist.items():
                combined_names[m] = {"ip": info.get("ip", ""), "name": info.get("name", "")}
            for d in raw_devs:
                mac = str(d.get("mac") or "").lower().strip()
                if not mac:
                    continue
                cleaned = _clean_router_name(d.get("devname"), mac)
                existing = combined_names.get(mac, {"ip": "", "name": ""})
                if cleaned and not existing.get("name"):
                    existing["name"] = cleaned
                combined_names[mac] = existing
            if combined_names:
                await self.sync_router_names_to_db(db, combined_names)
                if self._last_db_devices_ts == 0.0:
                    await self._refresh_db_lookups(db)

        wan = data.get("wan") or {}
        down_bps = _safe_int(wan.get("downspeed"))
        up_bps = _safe_int(wan.get("upspeed"))
        wan_down_total = _safe_int(wan.get("download"))
        wan_up_total = _safe_int(wan.get("upload"))

        if self._prev_wan_counters is not None:
            prx, ptx = self._prev_wan_counters
            self._pending_wan_delta[0] += max(0, wan_down_total - prx) if wan_down_total >= prx else 0
            self._pending_wan_delta[1] += max(0, wan_up_total - ptx) if wan_up_total >= ptx else 0
        self._prev_wan_counters = (wan_down_total, wan_up_total)

        parsed_devs: list[dict[str, Any]] = []
        total_router_dev_bytes = 0

        for d in raw_devs:
            mac = str(d.get("mac") or "").lower().strip()
            if not mac:
                continue
            r_down_bps = _safe_int(d.get("downspeed"))
            r_up_bps = _safe_int(d.get("upspeed"))
            r_down_bytes = _safe_int(d.get("download"))
            r_up_bytes = _safe_int(d.get("upload"))
            online = bool(d.get("online", True))

            dl_info = self._router_devicelist.get(mac, {})
            db_info = self._db_devices_by_mac.get(mac, {})
            ip = dl_info.get("ip") or db_info.get("ip") or ""
            if not db_info and ip:
                db_info = self._db_devices_by_ip.get(ip, {})
            cleaned_devname = _clean_router_name(d.get("devname"), mac)
            cleaned_dlname = _clean_router_name(dl_info.get("name"), mac)
            name = (
                db_info.get("name")
                or cleaned_devname
                or cleaned_dlname
                or db_info.get("vendor")
                or ip
                or mac
            )

            # Safe per-device counter deltas
            d_delta = 0
            u_delta = 0
            prev_dc = self._prev_dev_counters.get(mac)
            if prev_dc is not None:
                pd, pu = prev_dc
                d_delta = max(0, r_down_bytes - pd) if r_down_bytes >= pd else 0
                u_delta = max(0, r_up_bytes - pu) if r_up_bytes >= pu else 0
            self._prev_dev_counters[mac] = (r_down_bytes, r_up_bytes)

            pend = self._pending_dev_deltas.setdefault(mac, {"ip": ip, "name": name, "down": 0, "up": 0})
            pend["ip"] = ip or pend["ip"]
            pend["name"] = name or pend["name"]
            pend["down"] += d_delta
            pend["up"] += u_delta

            hist_d, hist_u = self._dev_24h_map.get(mac, (0, 0))
            today_d = hist_d + pend["down"]
            today_u = hist_u + pend["up"]
            dev_total = r_down_bytes + r_up_bytes
            total_router_dev_bytes += dev_total

            bypass_info = self._dns_bypass_map.get(mac)
            parsed_devs.append(
                {
                    "mac": mac,
                    "ip": ip,
                    "name": name,
                    "down_bps": r_down_bps,
                    "up_bps": r_up_bps,
                    "router_down_bytes": r_down_bytes,
                    "router_up_bytes": r_up_bytes,
                    "today_down_bytes": today_d,
                    "today_up_bytes": today_u,
                    "total_bytes": dev_total,
                    "share_pct": 0.0,
                    "online": online,
                    "conn_type": dl_info.get("conn_type", ""),
                    "signal": dl_info.get("signal"),
                    "wan_allowed": bool(dl_info.get("wan_allowed", True)),
                    "dns_bypass": bool(bypass_info),
                    "dns_bypass_reason": bypass_info.get("reason", "") if bypass_info else "",
                }
            )

            # Track recent bytes delta for DNS bypass check
            delta_tot = d_delta + u_delta
            if delta_tot > 0:
                hist_b = self._recent_bytes_15m.setdefault(mac, [])
                hist_b.append((now, delta_tot))
                cutoff_b = now - 900
                if len(hist_b) > 120 or (hist_b and hist_b[0][0] < cutoff_b):
                    self._recent_bytes_15m[mac] = [(t, b) for t, b in hist_b if t >= cutoff_b]

        denom = total_router_dev_bytes or (wan_down_total + wan_up_total)
        if denom > 0:
            for item in parsed_devs:
                item["share_pct"] = round((item["total_bytes"] / denom) * 100.0, 1)

        parsed_devs.sort(
            key=lambda x: (x["down_bps"] + x["up_bps"], x["total_bytes"]),
            reverse=True,
        )

        self._source = "miwifi"
        self._latest_network = {
            "down_bps": down_bps,
            "up_bps": up_bps,
            "capacity_mbps": capacity_mbps,
            "router_down_bytes": wan_down_total,
            "router_up_bytes": wan_up_total,
            "today_down_bytes": self._today_wan_totals[0] + self._pending_wan_delta[0],
            "today_up_bytes": self._today_wan_totals[1] + self._pending_wan_delta[1],
        }
        self._latest_devices = parsed_devs
        self._ring.append({"ts": now, "down_bps": down_bps, "up_bps": up_bps})
        await self._check_bandwidth_alerts(db, now)
        await self._check_dns_bypass(db, now)
        return True

    async def _check_bandwidth_alerts(self, db: aiosqlite.Connection, now: int) -> None:
        now_mono = time.monotonic()
        if now_mono - self._last_bw_alert_check_ts < 30:
            return
        self._last_bw_alert_check_ts = now_mono

        try:
            quota_gb = float(await get_setting(db, "daily_device_quota_gb", "15"))
        except ValueError:
            quota_gb = 15.0
        try:
            speed_mbps = float(await get_setting(db, "sustained_speed_mbps", "80"))
        except ValueError:
            speed_mbps = 80.0
        try:
            speed_mins = max(1, int(await get_setting(db, "sustained_speed_minutes", "3")))
        except ValueError:
            speed_mins = 3

        today_key = time.strftime("%Y-%m-%d", time.localtime(now))
        # Prune stale date keys
        if len(self._quota_alerted) > 200:
            self._quota_alerted = {(m, d) for (m, d) in self._quota_alerted if d == today_key}

        quota_bytes = quota_gb * (1024 ** 3)
        for dev in self._latest_devices:
            mac = dev["mac"]
            name = dev["name"]
            if quota_gb > 0:
                used = int(dev.get("today_down_bytes") or 0) + int(dev.get("today_up_bytes") or 0)
                qk = (mac, today_key)
                if used >= quota_bytes and qk not in self._quota_alerted:
                    self._quota_alerted.add(qk)
                    used_gb = used / (1024 ** 3)
                    await alert_manager.emit_event(
                        db,
                        severity="warning",
                        source=f"quota:{mac}",
                        title=f"{name} exceeded {quota_gb:g} GB daily quota",
                        detail=f"Used {used_gb:.1f} GB in the last 24 hours ({dev.get('ip') or mac}).",
                    )

            if speed_mbps > 0:
                cur_mbps = ((int(dev.get("down_bps") or 0) + int(dev.get("up_bps") or 0)) * 8.0) / 1_000_000.0
                if cur_mbps >= speed_mbps:
                    since = self._high_speed_since.setdefault(mac, now_mono)
                    elapsed = now_mono - since
                    last_alert = self._speed_alert_cooldown.get(mac, 0.0)
                    if elapsed >= speed_mins * 60 and (now_mono - last_alert) >= 1800:
                        self._speed_alert_cooldown[mac] = now_mono
                        await alert_manager.emit_event(
                            db,
                            severity="warning",
                            source=f"speed:{mac}",
                            title=f"Sustained high traffic on {name}",
                            detail=f"Averaging over {speed_mbps:g} Mbps for {speed_mins}+ min (now {cur_mbps:.1f} Mbps).",
                        )
                else:
                    self._high_speed_since.pop(mac, None)

    async def _check_dns_bypass(self, db: aiosqlite.Connection, now: int) -> None:
        now_mono = time.monotonic()
        if now_mono - self._last_bypass_check_ts < 60:
            return
        self._last_bypass_check_ts = now_mono

        if get_adguard_status().get("state") != "connected":
            return

        async with db.execute(
            "SELECT DISTINCT client_ip FROM activity_log WHERE ts >= ?",
            (now - 1800,),
        ) as cur:
            active_dns_ips = {str(r["client_ip"]) for r in await cur.fetchall()}

        ignore_ips = {settings.gateway_ip, "192.168.31.10", "127.0.0.1", ""}
        self_mac = self._client.self_mac
        next_map: dict[str, dict[str, Any]] = {}

        for dev in self._latest_devices:
            mac = dev["mac"]
            ip = dev.get("ip") or ""
            if not dev.get("online") or mac == self_mac or ip in ignore_ips:
                self._bypass_strikes.pop(mac, None)
                continue
            cur_rate = int(dev.get("down_bps") or 0) + int(dev.get("up_bps") or 0)
            recent_bytes = sum(b for t, b in self._recent_bytes_15m.get(mac, []) if t >= now - 900)
            has_traffic = cur_rate >= 15_000 or recent_bytes >= 512 * 1024
            has_dns = ip in active_dns_ips

            if has_dns:
                self._bypass_strikes.pop(mac, None)
                continue

            if has_traffic:
                strikes = self._bypass_strikes.get(mac, 0) + 1
                self._bypass_strikes[mac] = strikes
                if strikes >= 3:
                    reason = "Active router traffic with zero AdGuard DNS queries in 30m"
                    next_map[mac] = {"ip": ip, "name": dev["name"], "reason": reason, "strikes": strikes, "ts": now}
                    last_alert = self._bypass_alert_cooldown.get(mac, 0.0)
                    if (now_mono - last_alert) >= 21600:
                        self._bypass_alert_cooldown[mac] = now_mono
                        await alert_manager.emit_event(
                            db,
                            severity="warning",
                            source=f"dns_bypass:{mac}",
                            title=f"Possible DNS bypass on {dev['name']}",
                            detail=f"{dev['name']} ({ip}) is transferring data with no AdGuard queries in 30 min (check IPv6 DNS or DoH).",
                        )
            # If idle and no DNS, keep existing status cleared

        self._dns_bypass_map = next_map

    async def set_device_internet(self, mac: str, paused: bool) -> dict[str, Any]:
        db = await get_db()
        router_url = (await get_setting(db, "router_url", settings.router_url)).strip().rstrip("/")
        router_password = await get_setting(db, "router_password", settings.router_password)
        if not router_url or not router_password:
            return {"ok": False, "message": "Xiaomi router credentials are not configured"}
        allow = not paused
        async with httpx.AsyncClient(timeout=6.0) as client:
            ok, msg = await self._client.set_mac_wan(client, router_url, router_password, mac, allow)
            if ok:
                mac_l = mac.lower().strip()
                meta = self._router_devicelist.setdefault(mac_l, {"ip": "", "name": "", "conn_type": "", "signal": None, "wan_allowed": allow})
                meta["wan_allowed"] = allow
                for d in self._latest_devices:
                    if d["mac"] == mac_l:
                        d["wan_allowed"] = allow
                self._last_devicelist_ts = 0.0
            return {"ok": ok, "wan_allowed": allow if ok else not allow, "message": msg}

    async def poll_once(self, client: httpx.AsyncClient) -> None:
        db = await get_db()
        await self._refresh_db_lookups(db)

        router_url = (await get_setting(db, "router_url", settings.router_url)).strip().rstrip("/")
        router_password = await get_setting(db, "router_password", settings.router_password)
        try:
            capacity_mbps = max(1, int(await get_setting(db, "wan_capacity_mbps", str(settings.wan_capacity_mbps))))
        except ValueError:
            capacity_mbps = settings.wan_capacity_mbps

        now = int(time.time())
        used_router = False

        if router_password and router_url:
            if time.monotonic() >= self._auth_backoff_until:
                used_router = await self._poll_miwifi(client, db, router_url, router_password, capacity_mbps, now)
        else:
            self._router_status = {
                "state": "unconfigured",
                "message": "Enter Xiaomi router admin password in Events and settings for whole-network and per-device speeds",
                "url": router_url,
                "last_success": None,
            }

        if not used_router:
            self._poll_host_fallback(now, capacity_mbps)

        await self._flush_to_db(db, now)

        if hub.client_count("telemetry") > 0:
            await hub.broadcast(
                "telemetry",
                {
                    "type": "bandwidth_tick",
                    "ts": now,
                    "source": self._source,
                    "router_status": self._router_status,
                    "network": self._latest_network,
                    "devices": self._latest_devices[:50],
                },
            )


bandwidth_monitor = BandwidthMonitor()


def invalidate_router_session() -> None:
    bandwidth_monitor.invalidate_session()


async def test_router_connection(url: str, password: str) -> dict[str, Any]:
    base = url.strip().rstrip("/")
    if not base:
        return {"ok": False, "state": "unconfigured", "message": "Router URL is empty"}
    if not password:
        return {"ok": False, "state": "auth_required", "message": "Router admin password is required"}

    client = MiWiFiClient()
    async with httpx.AsyncClient(timeout=5.0) as http:
        ok, state, msg = await client.login(http, base, password)
        if not ok:
            return {"ok": False, "state": state, "message": msg}
        data, st, smsg = await client.fetch_status(http, base, password)
        if not data:
            return {"ok": False, "state": st, "message": smsg}
        wan = data.get("wan") or {}
        devs = data.get("dev") or []
        return {
            "ok": True,
            "state": "connected",
            "message": f"Connected to Xiaomi router ({len(devs)} devices reported)",
            "wan_down_bps": _safe_int(wan.get("downspeed")),
            "wan_up_bps": _safe_int(wan.get("upspeed")),
            "device_count": len(devs),
        }


async def set_device_internet_access(mac: str, paused: bool) -> dict[str, Any]:
    return await bandwidth_monitor.set_device_internet(mac, paused)


async def sync_router_names_now() -> dict[str, Any]:
    db = await get_db()
    router_url = (await get_setting(db, "router_url", settings.router_url)).strip().rstrip("/")
    router_password = await get_setting(db, "router_password", settings.router_password)
    if not router_url or not router_password:
        return {"ok": False, "message": "Xiaomi router credentials are not configured", "updated": 0, "names": []}

    client = MiWiFiClient()
    async with httpx.AsyncClient(timeout=5.0) as http:
        data, state, msg = await client.fetch_status(http, router_url, router_password)
        if not data:
            return {"ok": False, "state": state, "message": msg, "updated": 0, "names": []}
        dl = await client.fetch_devicelist(http)

    combined: dict[str, dict[str, str]] = {}
    for m, info in (dl or {}).items():
        combined[m] = {"ip": info.get("ip", ""), "name": info.get("name", "")}
    for d in data.get("dev") or []:
        mac = str(d.get("mac") or "").lower().strip()
        if not mac:
            continue
        cleaned = _clean_router_name(d.get("devname"), mac)
        existing = combined.get(mac, {"ip": "", "name": ""})
        if cleaned and not existing.get("name"):
            existing["name"] = cleaned
        combined[mac] = existing

    synced = await bandwidth_monitor.sync_router_names_to_db(db, combined)
    return {
        "ok": True,
        "updated": len(synced),
        "names": synced,
        "message": f"Synced {len(synced)} device names from router",
    }


async def bandwidth_loop() -> None:
    await asyncio.sleep(1.5)
    async with httpx.AsyncClient(timeout=4.0) as client:
        while True:
            try:
                await bandwidth_monitor.poll_once(client)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Bandwidth loop error: %s", exc)
            await asyncio.sleep(max(1, settings.bandwidth_poll_sec))
