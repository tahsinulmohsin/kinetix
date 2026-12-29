from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Optional

import httpx

IGNORED_ROUTER_NAMES = {"wlan0", "eth0", "unknown", "*", "none", "null"}
HEX12_RE = re.compile(r"^[0-9a-f]{12}$")
MAC_RE = re.compile(r"^([0-9a-f]{2}[:\-]){5}[0-9a-f]{2}$")


def clean_router_name(name: Any, mac: str = "") -> str:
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


def safe_int(val: Any) -> int:
    try:
        return max(0, int(float(val or 0)))
    except Exception:
        return 0


def rssi_dbm_to_pct(dbm: int) -> int:
    """Linearly map Wi-Fi RSSI (-90 dBm .. -35 dBm) to 0..100%."""
    if dbm >= 0:
        return max(0, min(100, int(dbm)))
    pct = ((dbm + 90) / 55.0) * 100.0
    return max(0, min(100, int(round(pct))))


@dataclass
class RouterConfig:
    provider: str = "miwifi"
    url: str = ""
    username: str = ""
    password: str = ""
    wan_iface: str = ""
    snmp_community: str = "public"

    def normalized_url(self) -> str:
        return (self.url or "").strip().rstrip("/")


@dataclass
class RouterCapabilities:
    wan_speed: bool = False
    per_device_bandwidth: bool = False
    wifi_signal: bool = False
    device_names: bool = False
    device_pause: bool = False
    wan_info: bool = False

    def to_dict(self) -> dict[str, bool]:
        return asdict(self)


class RouterProvider:
    provider_id: str = "none"
    display_name: str = "None"
    capabilities: RouterCapabilities = RouterCapabilities()

    def invalidate(self) -> None:
        pass

    async def poll_status(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        """
        Return (status_payload, state, message).
        status_payload shape:
          {
            "wan": {
              "downspeed": int | None,  # bytes/sec, or None to compute from download counter delta
              "upspeed": int | None,    # bytes/sec, or None to compute from upload counter delta
              "download": int,          # cumulative RX bytes
              "upload": int,            # cumulative TX bytes
            },
            "dev": [
              {
                "mac": str,
                "devname": str,
                "downspeed": int,
                "upspeed": int,
                "download": int,
                "upload": int,
                "online": bool,
              }
            ]
          }
        """
        return None, "disabled", "No router integration enabled"

    async def fetch_devicelist(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> dict[str, dict[str, Any]]:
        """Return mapping mac_lower -> {ip, name, conn_type, signal, wan_allowed}."""
        return {}

    async def fetch_wan_info(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> Optional[dict[str, Any]]:
        """Return {wan_type, link_up, router_uptime_sec, wan_ip, ipv6_addr} or None."""
        return None

    async def set_device_wan(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
        mac: str,
        allow: bool,
    ) -> tuple[bool, str]:
        return False, f"Internet pause is not supported by {self.display_name}"

    async def test_connection(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> dict[str, Any]:
        data, state, msg = await self.poll_status(client, cfg)
        if not data:
            return {"ok": False, "state": state, "message": msg, "provider": self.provider_id}
        wan = data.get("wan") or {}
        devs = data.get("dev") or []
        return {
            "ok": True,
            "state": "connected",
            "provider": self.provider_id,
            "message": f"Connected to {self.display_name}" + (f" ({len(devs)} devices reported)" if devs else ""),
            "wan_down_bps": safe_int(wan.get("downspeed")),
            "wan_up_bps": safe_int(wan.get("upspeed")),
            "device_count": len(devs),
        }
