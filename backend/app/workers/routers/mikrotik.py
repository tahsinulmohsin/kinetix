from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from .base import (
    RouterCapabilities,
    RouterConfig,
    RouterProvider,
    clean_router_name,
    rssi_dbm_to_pct,
    safe_int,
)

UPTIME_PART_RE = re.compile(r"(\d+)([wdhms])")
UPTIME_MULT = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_routeros_uptime(raw: str) -> int:
    total = 0
    for val, unit in UPTIME_PART_RE.findall(raw or ""):
        total += int(val) * UPTIME_MULT.get(unit, 0)
    return total


def pick_mikrotik_wan_iface(interfaces: list[dict[str, Any]], preferred: str = "") -> str:
    if preferred:
        for it in interfaces:
            if str(it.get("name") or "") == preferred:
                return preferred
        return preferred
    running = [it for it in interfaces if str(it.get("running") or "").lower() == "true"]
    pool = running or interfaces
    for pattern in ("pppoe", "wan", "ether1"):
        for it in pool:
            name = str(it.get("name") or "")
            if pattern in name.lower():
                return name
    return str(pool[0].get("name") or "") if pool else "ether1"


class MikroTikProvider(RouterProvider):
    """MikroTik RouterOS v7+ REST API provider."""

    provider_id = "mikrotik"
    display_name = "MikroTik RouterOS"
    capabilities = RouterCapabilities(
        wan_speed=True,
        per_device_bandwidth=False,
        wifi_signal=True,
        device_names=True,
        device_pause=True,
        wan_info=True,
    )

    def __init__(self) -> None:
        self._wan_name: str = ""

    def invalidate(self) -> None:
        self._wan_name = ""

    def _auth(self, cfg: RouterConfig) -> Optional[tuple[str, str]]:
        if not cfg.password:
            return None
        return ((cfg.username or "admin").strip(), cfg.password)

    async def _resolve_wan_iface(self, client: httpx.AsyncClient, cfg: RouterConfig) -> tuple[Optional[dict[str, Any]], str, str]:
        url = cfg.normalized_url()
        auth = self._auth(cfg)
        if not url:
            return None, "unconfigured", "Router URL is missing"
        if not auth:
            return None, "auth_required", "RouterOS password is missing"
        try:
            r = await client.get(f"{url}/rest/interface", auth=auth)
            if r.status_code in (401, 403):
                return None, "auth_required", "RouterOS rejected username or password"
            if r.status_code != 200:
                return None, "error", f"RouterOS REST API HTTP {r.status_code}"
            items = r.json()
            if not isinstance(items, list) or not items:
                return None, "error", "RouterOS returned no interfaces"
            chosen_name = pick_mikrotik_wan_iface(items, cfg.wan_iface.strip())
            self._wan_name = chosen_name
            match = next((i for i in items if str(i.get("name") or "") == chosen_name), items[0])
            return match, "connected", "Connected"
        except Exception as exc:
            return None, "unreachable", f"Cannot reach MikroTik: {exc.__class__.__name__}"

    async def poll_status(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        iface_obj, st, msg = await self._resolve_wan_iface(client, cfg)
        if not iface_obj:
            return None, st, msg
        url = cfg.normalized_url()
        auth = self._auth(cfg)
        wan_name = self._wan_name or str(iface_obj.get("name") or "ether1")
        rx_bytes = safe_int(iface_obj.get("rx-byte"))
        tx_bytes = safe_int(iface_obj.get("tx-byte"))
        down_bps: Optional[int] = None
        up_bps: Optional[int] = None

        try:
            mr = await client.post(
                f"{url}/rest/interface/monitor-traffic",
                json={"interface": wan_name, "once": ""},
                auth=auth,
            )
            if mr.status_code == 200:
                mdata = mr.json()
                row = mdata[0] if isinstance(mdata, list) and mdata else (mdata if isinstance(mdata, dict) else {})
                if row:
                    # RouterOS returns bits per second
                    down_bps = safe_int(row.get("rx-bits-per-second")) // 8
                    up_bps = safe_int(row.get("tx-bits-per-second")) // 8
        except Exception:
            pass

        return {
            "wan": {
                "downspeed": down_bps,
                "upspeed": up_bps,
                "download": rx_bytes,
                "upload": tx_bytes,
            },
            "dev": [],
        }, "connected", "Connected"

    async def fetch_devicelist(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> dict[str, dict[str, Any]]:
        url = cfg.normalized_url()
        auth = self._auth(cfg)
        if not url or not auth:
            return {}
        out: dict[str, dict[str, Any]] = {}
        try:
            # Wi-Fi signal lookup (legacy wireless or newer wifiwave2/wifi)
            wifi_map: dict[str, dict[str, Any]] = {}
            for ep in ("/rest/interface/wireless/registration-table", "/rest/interface/wifi/registration-table"):
                try:
                    wr = await client.get(f"{url}{ep}", auth=auth)
                    if wr.status_code == 200 and isinstance(wr.json(), list):
                        for entry in wr.json():
                            mac = str(entry.get("mac-address") or "").lower().strip()
                            if not mac:
                                continue
                            sig_raw = str(entry.get("signal-strength") or entry.get("signal") or "").split("@")[0]
                            sig_pct = None
                            try:
                                sig_pct = rssi_dbm_to_pct(int(sig_raw))
                            except Exception:
                                pass
                            band = str(entry.get("interface") or "").lower()
                            conn_type = "wifi_5g" if ("5" in band or "ac" in band or "ax" in band) else "wifi_2g"
                            wifi_map[mac] = {"conn_type": conn_type, "signal": sig_pct}
                        if wifi_map:
                            break
                except Exception:
                    continue

            # Paused MACs via kinetix-pause firewall filter rules
            paused_macs: set[str] = set()
            try:
                fr = await client.get(f"{url}/rest/ip/firewall/filter", auth=auth)
                if fr.status_code == 200 and isinstance(fr.json(), list):
                    for rule in fr.json():
                        comment = str(rule.get("comment") or "")
                        if comment.startswith("kinetix-pause:") and str(rule.get("disabled") or "").lower() != "true":
                            paused_macs.add(comment.split(":", 1)[1].lower().strip())
            except Exception:
                pass

            dr = await client.get(f"{url}/rest/ip/dhcp-server/lease", auth=auth)
            if dr.status_code == 200 and isinstance(dr.json(), list):
                for lease in dr.json():
                    mac = str(lease.get("mac-address") or "").lower().strip()
                    if not mac:
                        continue
                    ip = str(lease.get("active-address") or lease.get("address") or "").strip()
                    name = clean_router_name(lease.get("host-name") or lease.get("comment"), mac)
                    w = wifi_map.get(mac) or {}
                    out[mac] = {
                        "ip": ip,
                        "name": name,
                        "conn_type": w.get("conn_type") or "ethernet",
                        "signal": w.get("signal"),
                        "wan_allowed": mac not in paused_macs,
                    }
        except Exception:
            pass
        return out

    async def fetch_wan_info(self, client: httpx.AsyncClient, cfg: RouterConfig) -> Optional[dict[str, Any]]:
        url = cfg.normalized_url()
        auth = self._auth(cfg)
        if not url or not auth:
            return None
        try:
            wan_iface = self._wan_name or cfg.wan_iface.strip()
            wan_ip = ""
            if wan_iface:
                ar = await client.get(f"{url}/rest/ip/address", auth=auth)
                if ar.status_code == 200 and isinstance(ar.json(), list):
                    for addr in ar.json():
                        if str(addr.get("interface") or "") == wan_iface:
                            wan_ip = str(addr.get("address") or "").split("/")[0].strip()
                            break
            uptime_sec = 0
            rr = await client.get(f"{url}/rest/system/resource", auth=auth)
            if rr.status_code == 200 and isinstance(rr.json(), dict):
                uptime_sec = parse_routeros_uptime(str(rr.json().get("uptime") or ""))
            return {
                "wan_type": "pppoe" if "pppoe" in wan_iface.lower() else "dhcp",
                "link_up": bool(wan_ip or uptime_sec > 0),
                "router_uptime_sec": uptime_sec,
                "wan_ip": wan_ip,
                "ipv6_addr": "",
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
        auth = self._auth(cfg)
        if not url or not auth:
            return False, "RouterOS credentials are not configured"
        mac_up = mac.strip().upper()
        tag = f"kinetix-pause:{mac_up.lower()}"
        try:
            fr = await client.get(f"{url}/rest/ip/firewall/filter", auth=auth)
            if fr.status_code != 200:
                return False, f"RouterOS firewall HTTP {fr.status_code}"
            rules = fr.json() if isinstance(fr.json(), list) else []
            existing = [r for r in rules if str(r.get("comment") or "").lower() == tag]
            if allow:
                for r in existing:
                    rid = r.get(".id")
                    if rid:
                        await client.delete(f"{url}/rest/ip/firewall/filter/{rid}", auth=auth)
                return True, "Internet resumed"
            if existing:
                return True, "Internet paused"
            pr = await client.put(
                f"{url}/rest/ip/firewall/filter",
                json={
                    "chain": "forward",
                    "src-mac-address": mac_up,
                    "action": "drop",
                    "comment": tag,
                },
                auth=auth,
            )
            if pr.status_code in (200, 201):
                return True, "Internet paused"
            return False, f"RouterOS firewall add failed (HTTP {pr.status_code})"
        except Exception as exc:
            return False, f"RouterOS request failed: {exc.__class__.__name__}"
