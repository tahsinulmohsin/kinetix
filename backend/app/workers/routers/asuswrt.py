from __future__ import annotations

import base64
import json
import re
from typing import Any, Optional

import httpx

from .base import (
    RouterCapabilities,
    RouterConfig,
    RouterProvider,
    clean_router_name,
    rssi_dbm_to_pct,
)

WANLINK_RE = re.compile(r"function\s+wanlink_(\w+)\(\)\s*\{\s*return\s+['\"]([^'\"]*)['\"]")


def parse_asus_hex_int(val: Any) -> int:
    s = str(val or "").strip()
    if not s:
        return 0
    try:
        return int(s, 16) if s.startswith(("0x", "0X")) else int(s, 16)
    except Exception:
        try:
            return int(s)
        except Exception:
            return 0


def parse_asus_appget(text: str) -> dict[str, Any]:
    """Parse combined JSON fragments or JS hooks from AsusWRT /appGet.cgi."""
    out: dict[str, Any] = {"rx": 0, "tx": 0, "clients": {}, "wan_ip": "", "wan_type": "", "link_up": False}
    raw = (text or "").strip()
    obj: dict[str, Any] = {}
    if raw:
        try:
            parsed_obj = json.loads(raw)
            if isinstance(parsed_obj, dict):
                obj = parsed_obj
        except Exception:
            dec = json.JSONDecoder()
            brace = raw.find("{")
            if brace >= 0:
                try:
                    parsed_obj, _ = dec.raw_decode(raw[brace:])
                    if isinstance(parsed_obj, dict):
                        obj = parsed_obj
                except Exception:
                    pass
    if obj:
        netdev = obj.get("netdev") or {}
        if isinstance(netdev, dict):
            out["rx"] = parse_asus_hex_int(netdev.get("INTERNET_rx") or netdev.get("WIRED_rx"))
            out["tx"] = parse_asus_hex_int(netdev.get("INTERNET_tx") or netdev.get("WIRED_tx"))
        cl = obj.get("get_clientlist") or {}
        if isinstance(cl, dict):
            out["clients"] = cl
    for key, val in WANLINK_RE.findall(raw):
        if key == "ipaddr":
            out["wan_ip"] = val.strip()
        elif key == "type":
            out["wan_type"] = val.strip().lower()
        elif key == "status":
            out["link_up"] = val.strip() == "1"
    return out


class AsusWrtProvider(RouterProvider):
    """AsusWRT and Asuswrt-Merlin HTTP API provider."""

    provider_id = "asuswrt"
    display_name = "AsusWRT / Merlin"
    capabilities = RouterCapabilities(
        wan_speed=True,
        per_device_bandwidth=False,
        wifi_signal=True,
        device_names=True,
        device_pause=False,
        wan_info=True,
    )

    def __init__(self) -> None:
        self.token: Optional[str] = None
        self.base_url: str = ""

    def invalidate(self) -> None:
        self.token = None

    async def _login(self, client: httpx.AsyncClient, cfg: RouterConfig) -> tuple[bool, str, str]:
        url = cfg.normalized_url()
        if not url:
            return False, "unconfigured", "Router URL is missing"
        if not cfg.password:
            return False, "auth_required", "AsusWRT password is missing"
        user = (cfg.username or "admin").strip()
        creds = base64.b64encode(f"{user}:{cfg.password}".encode("utf-8")).decode("ascii")
        self.base_url = url
        try:
            resp = await client.post(
                f"{url}/login.cgi",
                data={"login_authorization": creds},
                headers={"Referer": f"{url}/Main_Login.asp"},
            )
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            tok = str(data.get("asus_token") or resp.cookies.get("asus_token") or "").strip()
            if tok:
                self.token = tok
                return True, "connected", "Connected to AsusWRT"
            return False, "auth_required", "AsusWRT rejected credentials"
        except Exception as exc:
            return False, "unreachable", f"Cannot reach AsusWRT: {exc.__class__.__name__}"

    async def _appget(self, client: httpx.AsyncClient, cfg: RouterConfig, hook: str) -> Optional[str]:
        if not self.token or self.base_url != cfg.normalized_url():
            ok, _, _ = await self._login(client, cfg)
            if not ok:
                return None
        resp = await client.get(
            f"{cfg.normalized_url()}/appGet.cgi",
            params={"hook": hook},
            cookies={"asus_token": self.token or ""},
            headers={"User-Agent": "asusrouter-Android-DUTUtil-1.0.0.245"},
        )
        if resp.status_code in (401, 403):
            self.token = None
            return None
        if resp.status_code == 200:
            if "error_status" in resp.text and "asus_token" not in resp.text and len(resp.text) < 120:
                self.token = None
                return None
            return resp.text
        return None

    async def poll_status(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        if not self.token or self.base_url != cfg.normalized_url():
            ok, st, msg = await self._login(client, cfg)
            if not ok:
                return None, st, msg
        try:
            text = await self._appget(client, cfg, "netdev(appobj)")
            if text is None:
                ok, st, msg = await self._login(client, cfg)
                if not ok:
                    return None, st, msg
                text = await self._appget(client, cfg, "netdev(appobj)")
            if not text:
                return None, "error", "AsusWRT returned empty netdev response"
            parsed = parse_asus_appget(text)
            return {
                "wan": {
                    "downspeed": None,
                    "upspeed": None,
                    "download": parsed["rx"],
                    "upload": parsed["tx"],
                },
                "dev": [],
            }, "connected", "Connected"
        except Exception as exc:
            return None, "unreachable", f"AsusWRT poll error: {exc.__class__.__name__}"

    async def fetch_devicelist(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> dict[str, dict[str, Any]]:
        try:
            text = await self._appget(client, cfg, "get_clientlist()")
            if not text:
                return {}
            parsed = parse_asus_appget(text)
            cl = parsed.get("clients") or {}
            out: dict[str, dict[str, Any]] = {}
            for key, info in cl.items():
                if not isinstance(info, dict) or key in ("maclist", "ClientAPILevel"):
                    continue
                mac = str(info.get("mac") or key or "").lower().strip()
                if len(mac) < 12:
                    continue
                ip = str(info.get("ip") or "").strip()
                name = clean_router_name(info.get("nickName") or info.get("name"), mac)
                is_wl = str(info.get("isWL") or "0")
                conn_type = "ethernet" if is_wl == "0" else ("wifi_2g" if is_wl == "1" else "wifi_5g")
                rssi_raw = info.get("rssi")
                sig_pct = None
                if rssi_raw not in (None, ""):
                    try:
                        sig_pct = rssi_dbm_to_pct(int(rssi_raw))
                    except Exception:
                        sig_pct = None
                out[mac] = {
                    "ip": ip,
                    "name": name,
                    "conn_type": conn_type,
                    "signal": sig_pct,
                    "wan_allowed": True,
                }
            return out
        except Exception:
            return {}

    async def fetch_wan_info(self, client: httpx.AsyncClient, cfg: RouterConfig) -> Optional[dict[str, Any]]:
        try:
            text = await self._appget(client, cfg, "wanlink()")
            if not text:
                return None
            parsed = parse_asus_appget(text)
            if not parsed["wan_ip"] and not parsed["link_up"]:
                return None
            return {
                "wan_type": parsed["wan_type"],
                "link_up": parsed["link_up"],
                "router_uptime_sec": 0,
                "wan_ip": parsed["wan_ip"],
                "ipv6_addr": "",
            }
        except Exception:
            return None
