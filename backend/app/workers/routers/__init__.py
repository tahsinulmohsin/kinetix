from __future__ import annotations

from typing import Any

from .asuswrt import AsusWrtProvider
from .base import RouterCapabilities, RouterConfig, RouterProvider, clean_router_name, safe_int
from .mikrotik import MikroTikProvider
from .miwifi import MiWiFiProvider
from .openwrt import OpenWrtProvider
from .snmp import SnmpProvider


class NoneProvider(RouterProvider):
    provider_id = "none"
    display_name = "None (Server interface)"
    capabilities = RouterCapabilities()


ROUTER_PROVIDERS: dict[str, type[RouterProvider]] = {
    "miwifi": MiWiFiProvider,
    "openwrt": OpenWrtProvider,
    "mikrotik": MikroTikProvider,
    "asuswrt": AsusWrtProvider,
    "snmp": SnmpProvider,
    "none": NoneProvider,
}

PROVIDER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "miwifi",
        "name": "Xiaomi MiWiFi",
        "description": "Full WAN speed, per-device bandwidth, Wi-Fi band/signal, hostnames, PPPoE uptime, and internet pause.",
        "capabilities": MiWiFiProvider.capabilities.to_dict(),
        "fields": ["url", "password"],
    },
    {
        "id": "openwrt",
        "name": "OpenWrt",
        "description": "Uses /ubus JSON-RPC for WAN speed, DHCP hostnames, Wi-Fi signal/band, and WAN status.",
        "capabilities": OpenWrtProvider.capabilities.to_dict(),
        "fields": ["url", "username", "password", "wan_iface"],
    },
    {
        "id": "mikrotik",
        "name": "MikroTik RouterOS",
        "description": "Uses RouterOS v7+ REST API for WAN speed, DHCP names, Wi-Fi signal, uptime, and firewall pause.",
        "capabilities": MikroTikProvider.capabilities.to_dict(),
        "fields": ["url", "username", "password", "wan_iface"],
    },
    {
        "id": "asuswrt",
        "name": "AsusWRT / Merlin",
        "description": "Uses HTTP API for WAN traffic counters, client names, Wi-Fi band/RSSI, and WAN IP.",
        "capabilities": AsusWrtProvider.capabilities.to_dict(),
        "fields": ["url", "username", "password"],
    },
    {
        "id": "snmp",
        "name": "SNMP v2c (Generic)",
        "description": "Works with pfSense, OPNsense, Ubiquiti, TP-Link, Linux gateways, and any SNMPv2c router.",
        "capabilities": SnmpProvider.capabilities.to_dict(),
        "fields": ["url", "snmp_community", "wan_iface"],
    },
    {
        "id": "none",
        "name": "None (Server interface only)",
        "description": "No router API required. Tracks the server network interface while keeping DNS, discovery, and probes active.",
        "capabilities": NoneProvider.capabilities.to_dict(),
        "fields": [],
    },
]


def create_provider(provider_id: str, self_mac: str = "00:00:00:00:00:00") -> RouterProvider:
    pid = (provider_id or "miwifi").strip().lower()
    cls = ROUTER_PROVIDERS.get(pid, NoneProvider)
    if cls is MiWiFiProvider:
        return MiWiFiProvider(self_mac=self_mac)
    return cls()


__all__ = [
    "PROVIDER_CATALOG",
    "ROUTER_PROVIDERS",
    "AsusWrtProvider",
    "MiWiFiProvider",
    "MikroTikProvider",
    "NoneProvider",
    "OpenWrtProvider",
    "RouterCapabilities",
    "RouterConfig",
    "RouterProvider",
    "SnmpProvider",
    "clean_router_name",
    "create_provider",
    "safe_int",
]
