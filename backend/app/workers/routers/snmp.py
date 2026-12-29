from __future__ import annotations

import asyncio
import random
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from .base import RouterCapabilities, RouterConfig, RouterProvider, safe_int


def _encode_length(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _encode_length(len(value)) + value


def _encode_int(n: int) -> bytes:
    if n == 0:
        return _tlv(0x02, b"\x00")
    size = max(1, (n.bit_length() + 8) // 8)
    return _tlv(0x02, n.to_bytes(size, "big", signed=True))


def _encode_oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.strip(".").split(".") if p != ""]
    if len(parts) < 2:
        raise ValueError(f"Invalid OID: {oid}")
    out = bytearray([parts[0] * 40 + parts[1]])
    for sub in parts[2:]:
        if sub == 0:
            out.append(0)
            continue
        chunks = []
        while sub > 0:
            chunks.append(sub & 0x7F)
            sub >>= 7
        chunks.reverse()
        for i, ch in enumerate(chunks):
            out.append(ch | (0x80 if i < len(chunks) - 1 else 0))
    return _tlv(0x06, bytes(out))


def build_snmpv2c_request(community: str, pdu_tag: int, oids: list[str], request_id: int) -> bytes:
    varbinds = b"".join(_tlv(0x30, _encode_oid(oid) + b"\x05\x00") for oid in oids)
    pdu = (
        _encode_int(request_id)
        + _encode_int(0)
        + _encode_int(0)
        + _tlv(0x30, varbinds)
    )
    msg = (
        _encode_int(1)
        + _tlv(0x04, community.encode("utf-8"))
        + _tlv(pdu_tag, pdu)
    )
    return _tlv(0x30, msg)


def _read_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    tag = data[offset]
    offset += 1
    first = data[offset]
    offset += 1
    if first < 0x80:
        length = first
    else:
        nbytes = first & 0x7F
        length = int.from_bytes(data[offset:offset + nbytes], "big")
        offset += nbytes
    val = data[offset:offset + length]
    return tag, val, offset + length


def _decode_oid(raw: bytes) -> str:
    if not raw:
        return ""
    first = raw[0]
    parts = [first // 40, first % 40]
    idx = 1
    while idx < len(raw):
        val = 0
        while True:
            b = raw[idx]
            idx += 1
            val = (val << 7) | (b & 0x7F)
            if not (b & 0x80):
                break
        parts.append(val)
    return ".".join(str(p) for p in parts)


def parse_snmpv2c_response(data: bytes) -> tuple[int, list[tuple[str, Any]]]:
    tag, msg, _ = _read_tlv(data, 0)
    if tag != 0x30:
        raise ValueError("Invalid SNMP message")
    _, _, off = _read_tlv(msg, 0)
    _, _, off = _read_tlv(msg, off)
    pdu_tag, pdu, _ = _read_tlv(msg, off)
    if pdu_tag != 0xA2:
        raise ValueError(f"Unexpected PDU tag {pdu_tag:#x}")
    _, _, poff = _read_tlv(pdu, 0)
    _, err_raw, poff = _read_tlv(pdu, poff)
    err_status = int.from_bytes(err_raw, "big", signed=True)
    _, _, poff = _read_tlv(pdu, poff)
    _, vb_list, _ = _read_tlv(pdu, poff)

    results: list[tuple[str, Any]] = []
    voff = 0
    while voff < len(vb_list):
        _, vb, voff = _read_tlv(vb_list, voff)
        _, oid_raw, boff = _read_tlv(vb, 0)
        vtag, vraw, _ = _read_tlv(vb, boff)
        oid = _decode_oid(oid_raw)
        if vtag == 0x02:
            val: Any = int.from_bytes(vraw, "big", signed=True)
        elif vtag in (0x41, 0x42, 0x43, 0x46):
            val = int.from_bytes(vraw, "big", signed=False)
        elif vtag == 0x04:
            val = vraw.decode("utf-8", errors="replace")
        elif vtag == 0x06:
            val = _decode_oid(vraw)
        else:
            val = None
        results.append((oid, val))
    return err_status, results


class _SnmpUdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, future: asyncio.Future[bytes]) -> None:
        self.future = future

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if not self.future.done():
            self.future.set_result(data)

    def error_received(self, exc: Exception) -> None:
        if not self.future.done():
            self.future.set_exception(exc)


async def _snmp_exchange(host: str, port: int, packet: bytes, timeout: float = 2.5) -> bytes:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[bytes] = loop.create_future()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _SnmpUdpProtocol(fut),
        remote_addr=(host, port),
    )
    try:
        transport.sendto(packet)
        return await asyncio.wait_for(fut, timeout=timeout)
    finally:
        transport.close()


async def snmp_get(host: str, port: int, community: str, oids: list[str]) -> dict[str, Any]:
    pkt = build_snmpv2c_request(community, 0xA0, oids, random.randint(1, 0x7FFFFFFF))
    raw = await _snmp_exchange(host, port, pkt)
    err, pairs = parse_snmpv2c_response(raw)
    if err != 0:
        raise RuntimeError(f"SNMP error status {err}")
    return {oid: val for oid, val in pairs}


async def snmp_walk(host: str, port: int, community: str, base_oid: str, max_steps: int = 64) -> dict[str, Any]:
    prefix = base_oid.strip(".") + "."
    cur = base_oid.strip(".")
    out: dict[str, Any] = {}
    for _ in range(max_steps):
        pkt = build_snmpv2c_request(community, 0xA1, [cur], random.randint(1, 0x7FFFFFFF))
        raw = await _snmp_exchange(host, port, pkt)
        err, pairs = parse_snmpv2c_response(raw)
        if err != 0 or not pairs:
            break
        oid, val = pairs[0]
        if not oid.startswith(prefix) or val is None:
            break
        out[oid[len(prefix):]] = val
        cur = oid
    return out


def parse_snmp_host_port(raw_url: str) -> tuple[str, int]:
    s = (raw_url or "").strip()
    if "://" in s:
        p = urlparse(s)
        return (p.hostname or s), (p.port if p.port and p.port not in (80, 443) else 161)
    if ":" in s and s.count(":") == 1:
        h, ps = s.split(":", 1)
        try:
            return h.strip(), int(ps.strip())
        except ValueError:
            pass
    return s, 161


class SnmpProvider(RouterProvider):
    """Generic SNMPv2c router provider (pfSense, OPNsense, Ubiquiti, TP-Link, Linux, etc.)."""

    provider_id = "snmp"
    display_name = "SNMP v2c (Generic)"
    capabilities = RouterCapabilities(
        wan_speed=True,
        per_device_bandwidth=False,
        wifi_signal=False,
        device_names=False,
        device_pause=False,
        wan_info=True,
    )

    def __init__(self) -> None:
        self._if_index: Optional[str] = None
        self._use_hc: bool = True

    def invalidate(self) -> None:
        self._if_index = None
        self._use_hc = True

    async def _resolve_if_index(self, host: str, port: int, community: str, preferred: str) -> Optional[str]:
        if preferred.isdigit():
            return preferred
        descrs = await snmp_walk(host, port, community, "1.3.6.1.2.1.2.2.1.2")
        if not descrs:
            return None
        if preferred:
            pref_low = preferred.lower()
            for idx, name in descrs.items():
                if pref_low in str(name).lower():
                    return idx
        statuses = await snmp_walk(host, port, community, "1.3.6.1.2.1.2.2.1.8")
        candidates = [idx for idx, st in statuses.items() if st == 1] or list(descrs.keys())
        for kw in ("pppoe", "wan", "eth0", "ether1", "igb0", "em0"):
            for idx in candidates:
                if kw in str(descrs.get(idx, "")).lower():
                    return idx
        for idx in candidates:
            name = str(descrs.get(idx, "")).lower()
            if name not in ("lo", "lo0", "loopback"):
                return idx
        return candidates[0] if candidates else None

    async def poll_status(
        self,
        client: httpx.AsyncClient,
        cfg: RouterConfig,
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        host, port = parse_snmp_host_port(cfg.url)
        community = (cfg.snmp_community or "public").strip()
        if not host:
            return None, "unconfigured", "Router IP/host is missing"
        try:
            if not self._if_index:
                self._if_index = await self._resolve_if_index(host, port, community, cfg.wan_iface.strip())
            if not self._if_index:
                return None, "error", "No SNMP interfaces found (check community string)"

            idx = self._if_index
            in_oid = f"1.3.6.1.2.1.31.1.1.1.6.{idx}" if self._use_hc else f"1.3.6.1.2.1.2.2.1.10.{idx}"
            out_oid = f"1.3.6.1.2.1.31.1.1.1.10.{idx}" if self._use_hc else f"1.3.6.1.2.1.2.2.1.16.{idx}"
            vals = await snmp_get(host, port, community, [in_oid, out_oid])
            rx = vals.get(in_oid)
            tx = vals.get(out_oid)
            if (rx is None or tx is None) and self._use_hc:
                self._use_hc = False
                in_oid = f"1.3.6.1.2.1.2.2.1.10.{idx}"
                out_oid = f"1.3.6.1.2.1.2.2.1.16.{idx}"
                vals = await snmp_get(host, port, community, [in_oid, out_oid])
                rx = vals.get(in_oid)
                tx = vals.get(out_oid)
            if rx is None or tx is None:
                return None, "error", f"SNMP counters unavailable for interface index {idx}"
            return {
                "wan": {
                    "downspeed": None,
                    "upspeed": None,
                    "download": safe_int(rx),
                    "upload": safe_int(tx),
                },
                "dev": [],
            }, "connected", "Connected"
        except asyncio.TimeoutError:
            return None, "unreachable", f"SNMP timeout reaching {host}:{port}"
        except Exception as exc:
            return None, "unreachable", f"SNMP error: {exc.__class__.__name__}"

    async def fetch_wan_info(self, client: httpx.AsyncClient, cfg: RouterConfig) -> Optional[dict[str, Any]]:
        host, port = parse_snmp_host_port(cfg.url)
        community = (cfg.snmp_community or "public").strip()
        if not host:
            return None
        try:
            vals = await snmp_get(host, port, community, ["1.3.6.1.2.1.1.3.0"])
            ticks = vals.get("1.3.6.1.2.1.1.3.0")
            uptime_sec = int(ticks // 100) if isinstance(ticks, int) else 0
            return {
                "wan_type": "snmp",
                "link_up": True,
                "router_uptime_sec": uptime_sec,
                "wan_ip": "",
                "ipv6_addr": "",
            }
        except Exception:
            return None
