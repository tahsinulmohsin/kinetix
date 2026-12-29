from __future__ import annotations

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


def parse_openwrt_wan_status(data: dict[str, Any]) -> dict[str, Any]:
    ipv4_list = data.get("ipv4-address") or []
    wan_ip = ""
    if isinstance(ipv4_list, list) and ipv4_list and isinstance(ipv4_list[0], dict):
        wan_ip = str(ipv4_list[0].get("address") or "").strip()
    ipv6_list = data.get("ipv6-address") or data.get("ipv6-prefix") or []
    ipv6_addr = ""
    if isinstance(ipv6_list, list) and ipv6_list and isinstance(ipv6_list[0], dict):
        ipv6_addr = str(ipv6_list[0].get("address") or "").strip()
    return {
        "wan_type": str(data.get("proto") or "").lower(),
        "link_up": bool(data.get("up", False)),
        "router_uptime_sec": safe_int(data.get("uptime")),
        "wan_ip": wan_ip,
        "ipv6_addr": ipv6_addr,
        "l3_device": str(data.get("l3_device") or data.get("device") or "").strip(),
    }


def parse_openwrt_devices(
    host_hints: Optional[dict[str, Any]],
    dhcp_leases: Optional[list[dict[str, Any]]],
    wifi_assoc: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    wifi_map = wifi_assoc or {}

    if isinstance(host_hints, dict):
        for raw_mac, info in host_hints.items():
            mac = str(raw_mac or "").lower().strip()
            if not mac or not isinstance(info, dict):
                continue
            ips = info.get("ipaddrs") or []
            ip = str(ips[0]) if isinstance(ips, list) and ips else ""
            name = clean_router_name(info.get("name"), mac)
            w = wifi_map.get(mac) or {}
            out[mac] = {
                "ip": ip,
                "name": name,
                "conn_type": w.get("conn_type") or "ethernet",
                "signal": w.get("signal"),
                "wan_allowed": True,
            }

    for lease in dhcp_leases or []:
        if not isinstance(lease, dict):
            continue
        mac = str(lease.get("macaddr") or "").lower().strip()
        if not mac:
            continue
        ip = str(lease.get("ipaddr") or "").strip()
        name = clean_router_name(lease.get("hostname"), mac)
        w = wifi_map.get(mac) or {}
        existing = out.get(mac)
        if existing:
            if ip and not existing["ip"]:
                existing["ip"] = ip
            if name and not existing["name"]:
                existing["name"] = name
        else:
            out[mac] = {
                "ip": ip,
                "name": name,
                "conn_type": w.get("conn_type") or "ethernet",
                "signal": w.get("signal"),
                "wan_allowed": True,
            }
    return out


class OpenWrtProvider(RouterProvider):
    """OpenWrt provider using JSON-RPC 2.0 /ubus API."""

    provider_id = "openwrt"
    display_name = "OpenWrt"
    capabilities = RouterCapabilities(
        wan_speed=True,
        per_device_bandwidth=False,
        wifi_signal=True,
        device_names=True,
        device_pause=False,
        wan_info=True,
    )

    def __init__(self) -> None:
        self.session_id: Optional[str] = None
        self.base_url: str = ""
        self._req_id: int = 1
        self._cached_l3_dev: str = ""

    def invalidate(self) -> None:
        self.session_id = None
        self._cached_l3_dev = ""

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    async def _ubus_call(
        self,
        client: httpx.AsyncClient,
        url: str,
        sid: str,
        obj: str,
        method: str,
        params: Optional[dict[str, Any]] = None,
    ) -> tuple[Optional[Any], int]:
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "call",
            "params": [sid, obj, method, params or {}],
        }
        resp = await client.post(f"{url}/ubus", json=payload)
        if resp.status_code != 200:
            return None, resp.status_code
        body = resp.json()
        if "error" in body:
            code = int(body["error"].get("code") or -1)
            return None, code
        result = body.get("result")
        if isinstance(result, list) and len(result) >= 1:
            rc = int(result[0])
            data = result[1] if len(result) >= 2 else {}
            return data, rc
        return None, -1

    async def _ensure_session(self, client: httpx.AsyncClient, cfg: RouterConfig) -> tuple[bool, str, str]:
        url = cfg.normalized_url()
        if not url:
            return False, "unconfigured", "Router URL is missing"
        if not cfg.password:
            return False, "auth_required", "OpenWrt password is missing"
        if self.session_id and self.base_url == url:
            return True, "connected", "Connected"
        self.base_url = url
        username = (cfg.username or "root").strip()
        try:
            data, rc = await self._ubus_call(
                client,
                url,
                "00000000000000000000000000000000",
                "session",
                "login",
                {"username": username, "password": cfg.password},
            )
            if rc == 0 and isinstance(data, dict) and data.get("ubus_rpc_session"):
                self.session_id = str(data["ubus_rpc_session"])
                return True, "connected", "Connected to OpenWrt"
            if rc == 404:
                return False, "unreachable", "OpenWrt /ubus endpoint not found (install uhttpd-mod-ubus)"
            return False, "auth_required", f"OpenWrt login failed (code {rc})"
        except Exception as exc:
            return False, "unreachable", f"Cannot reach OpenWrt: {exc.__class__.__name__}"

    async def fetch_wan_info(self, client: httpx.AsyncClient, cfg: RouterConfig) -> Optional[dict[str, Any]]:
        ok, _, _ = await self._ensure_session(client, cfg)
        if not ok or not self.session_id:
            return None
        iface = (cfg.wan_iface or "wan").strip()
        try:
            data, rc = await self._ubus_call(
                client,
                cfg.normalized_url(),
                self.session_id,
                f"network.interface.{iface}",
                "status",
            )
            if rc in (-32002, 6):
                self.session_id = None
                return None
            if rc != 0 or not isinstance(data, dict):
                return None
            parsed = parse_openwrt_wan_status(data)
            if parsed.get("l3_device"):
                self._cached_l3_dev = parsed["l3_device"]
            return {
                "wan_type": parsed["wan_type"],
                "link_up": parsed["link_up"],
                "router_uptime_sec": parsed["router_uptime_sec"],
                "wan_ip": parsed["wan_ip"],
                "ipv6_addr": parsed["ipv6_addr"],
            }
        except Exception:
            return None

    async def poll_status(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        ok, st, msg = await self._ensure_session(client, cfg)
        if not ok or not self.session_id:
            return None, st, msg
        url = cfg.normalized_url()
        iface = (cfg.wan_iface or "wan").strip()
        try:
            dev_name = self._cached_l3_dev or iface
            # Resolve l3_device via network.interface.<wan>.status once
            if not self._cached_l3_dev:
                wdata, wrc = await self._ubus_call(client, url, self.session_id, f"network.interface.{iface}", "status")
                if wrc in (-32002, 6):
                    self.session_id = None
                    ok, st, msg = await self._ensure_session(client, cfg)
                    if not ok or not self.session_id:
                        return None, st, msg
                    wdata, wrc = await self._ubus_call(client, url, self.session_id, f"network.interface.{iface}", "status")
                if wrc == 0 and isinstance(wdata, dict):
                    l3 = str(wdata.get("l3_device") or wdata.get("device") or "").strip()
                    if l3:
                        self._cached_l3_dev = l3
                        dev_name = l3

            ndata, nrc = await self._ubus_call(
                client,
                url,
                self.session_id,
                "network.device",
                "status",
                {"name": dev_name},
            )
            if nrc in (-32002, 6):
                self.session_id = None
                return None, "auth_required", "OpenWrt session expired"
            if nrc != 0 or not isinstance(ndata, dict):
                return None, "error", f"OpenWrt interface '{dev_name}' not found"

            stats = ndata.get("statistics") or {}
            rx_bytes = safe_int(stats.get("rx_bytes"))
            tx_bytes = safe_int(stats.get("tx_bytes"))
            return {
                "wan": {
                    "downspeed": None,
                    "upspeed": None,
                    "download": rx_bytes,
                    "upload": tx_bytes,
                },
                "dev": [],
            }, "connected", "Connected"
        except Exception as exc:
            return None, "unreachable", f"OpenWrt poll error: {exc.__class__.__name__}"

    async def _fetch_wifi_assoc(self, client: httpx.AsyncClient, url: str) -> dict[str, dict[str, Any]]:
        if not self.session_id:
            return {}
        out: dict[str, dict[str, Any]] = {}
        try:
            devs_data, rc = await self._ubus_call(client, url, self.session_id, "iwinfo", "devices")
            if rc != 0 or not isinstance(devs_data, dict):
                return {}
            for ifname in devs_data.get("devices") or []:
                info_data, irc = await self._ubus_call(client, url, self.session_id, "iwinfo", "info", {"device": ifname})
                freq = safe_int((info_data or {}).get("frequency")) if irc == 0 and isinstance(info_data, dict) else 0
                conn_type = "wifi_5g" if freq >= 4900 else "wifi_2g"
                assoc_data, arc = await self._ubus_call(client, url, self.session_id, "iwinfo", "assoclist", {"device": ifname})
                if arc != 0 or not isinstance(assoc_data, dict):
                    continue
                for entry in assoc_data.get("results") or []:
                    mac = str(entry.get("mac") or "").lower().strip()
                    if not mac:
                        continue
                    sig_raw = entry.get("signal")
                    sig_pct = rssi_dbm_to_pct(int(sig_raw)) if sig_raw is not None else None
                    out[mac] = {"conn_type": conn_type, "signal": sig_pct}
        except Exception:
            pass
        return out

    async def fetch_devicelist(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> dict[str, dict[str, Any]]:
        ok, _, _ = await self._ensure_session(client, cfg)
        if not ok or not self.session_id:
            return {}
        url = cfg.normalized_url()
        try:
            hints, _ = await self._ubus_call(client, url, self.session_id, "luci-rpc", "getHostHints")
            leases_data, lrc = await self._ubus_call(client, url, self.session_id, "luci-rpc", "getDHCPLeases")
            leases = (leases_data or {}).get("dhcp_leases") if lrc == 0 and isinstance(leases_data, dict) else []
            wifi_assoc = await self._fetch_wifi_assoc(client, url)
            return parse_openwrt_devices(hints if isinstance(hints, dict) else {}, leases, wifi_assoc)
        except Exception:
            return {}
