from __future__ import annotations

import hashlib
import random
import time
from typing import Any, Optional

import httpx

from .base import (
    RouterCapabilities,
    RouterConfig,
    RouterProvider,
    clean_router_name,
    safe_int,
)

MIWIFI_KEY = "a2ffa5c9be07488bbb04a3a47d3c5f6a"


def _build_nonce(mac: str) -> str:
    return f"0_{mac}_{int(time.time())}_{random.randint(1000, 9999)}"


def _hash_miwifi_password(password: str, nonce: str) -> str:
    inner = hashlib.sha1((password + MIWIFI_KEY).encode("utf-8")).hexdigest()
    return hashlib.sha1((nonce + inner).encode("utf-8")).hexdigest()


class MiWiFiProvider(RouterProvider):
    """Xiaomi MiWiFi LuCI API provider (verified on RA67 ROM 1.0.105 SHA-1 mode)."""

    provider_id = "miwifi"
    display_name = "Xiaomi MiWiFi"
    capabilities = RouterCapabilities(
        wan_speed=True,
        per_device_bandwidth=True,
        wifi_signal=True,
        device_names=True,
        device_pause=True,
        wan_info=True,
    )

    def __init__(self, self_mac: str = "00:00:00:00:00:00") -> None:
        self.token: Optional[str] = None
        self.base_url: str = ""
        self.self_mac: str = self_mac

    def invalidate(self) -> None:
        self.token = None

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

    async def fetch_status(
        self,
        client: httpx.AsyncClient,
        url: str,
        password: str,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        if not self.token or self.base_url != url.strip().rstrip("/"):
            ok, st, msg = await self.login(client, url, password)
            if not ok:
                return None, st, msg
        try:
            data = await self._get_api(client, "misystem/status")
            if data is None:
                ok, st, msg = await self.login(client, url, password)
                if not ok:
                    return None, st, msg
                data = await self._get_api(client, "misystem/status")
                if data is None:
                    return None, "error", "Router returned unexpected status response"
            return data, "connected", "Connected"
        except Exception as exc:
            return None, "unreachable", f"Router poll error: {exc.__class__.__name__}"

    async def poll_status(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        return await self.fetch_status(client, cfg.normalized_url(), cfg.password)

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

    async def fetch_devicelist(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> dict[str, dict[str, Any]]:
        if not self.token or not self.base_url:
            if cfg.normalized_url() and cfg.password:
                ok, _, _ = await self.login(client, cfg.normalized_url(), cfg.password)
                if not ok:
                    return {}
            else:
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
                name = clean_router_name(item.get("name"), mac) or clean_router_name(item.get("oname"), mac)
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

    async def fetch_wan_info(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> Optional[dict[str, Any]]:
        url = cfg.normalized_url()
        password = cfg.password
        if not url or not password:
            return None
        try:
            if not self.token or self.base_url != url:
                ok, _, _ = await self.login(client, url, password)
                if not ok:
                    return None
            wan_resp = await self._get_api(client, "xqnetwork/wan_info")
            if wan_resp is None:
                ok, _, _ = await self.login(client, url, password)
                if not ok:
                    return None
                wan_resp = await self._get_api(client, "xqnetwork/wan_info")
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
                pppoe = await self._get_api(client, "xqnetwork/pppoe_status")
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
        except Exception:
            return None

    async def set_device_wan(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
        mac: str,
        allow: bool,
    ) -> tuple[bool, str]:
        url = cfg.normalized_url()
        password = cfg.password
        if not self.token or self.base_url != url:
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

    async def test_connection(self, client: httpx.AsyncClient, cfg: RouterConfig) -> dict[str, Any]:
        url = cfg.normalized_url()
        if not url:
            return {"ok": False, "state": "unconfigured", "provider": self.provider_id, "message": "Router URL is empty"}
        if not cfg.password:
            return {"ok": False, "state": "auth_required", "provider": self.provider_id, "message": "Router admin password is required"}
        ok, state, msg = await self.login(client, url, cfg.password)
        if not ok:
            return {"ok": False, "state": state, "provider": self.provider_id, "message": msg}
        data, st, smsg = await self.fetch_status(client, url, cfg.password)
        if not data:
            return {"ok": False, "state": st, "provider": self.provider_id, "message": smsg}
        wan = data.get("wan") or {}
        devs = data.get("dev") or []
        return {
            "ok": True,
            "state": "connected",
            "provider": self.provider_id,
            "message": f"Connected to Xiaomi router ({len(devs)} devices reported)",
            "wan_down_bps": safe_int(wan.get("downspeed")),
            "wan_up_bps": safe_int(wan.get("upspeed")),
            "device_count": len(devs),
        }
