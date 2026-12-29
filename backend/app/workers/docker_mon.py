from __future__ import annotations

import asyncio
import logging
import os
import re
import struct
import time
from typing import Any

import httpx

from ..config import settings
from ..db import get_db
from ..ws_manager import hub
from .alerts import alert_manager

logger = logging.getLogger("netmon.docker")

_containers_cache: list[dict[str, Any]] = []
_docker_status: dict[str, Any] = {"available": False, "error": "Initializing", "last_poll": None}
_prev_states: dict[str, str] = {}
_restart_history: dict[str, list[float]] = {}
_mem_alert_cooldown: dict[str, float] = {}
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")


def _decode_docker_logs(raw: bytes) -> list[str]:
    """Decode Docker multiplexed stream frames (8-byte header) or plain text logs."""
    chunks: list[str] = []
    if len(raw) >= 8 and raw[0] in (1, 2) and raw[1:4] == b"\x00\x00\x00":
        pos = 0
        total = len(raw)
        while pos + 8 <= total:
            stream_type = raw[pos]
            if stream_type not in (0, 1, 2) or raw[pos + 1:pos + 4] != b"\x00\x00\x00":
                chunks.append(raw[pos:].decode("utf-8", errors="replace"))
                break
            length = struct.unpack(">I", raw[pos + 4:pos + 8])[0]
            pos += 8
            chunks.append(raw[pos:pos + length].decode("utf-8", errors="replace"))
            pos += length
        text = "".join(chunks)
    else:
        text = raw.decode("utf-8", errors="replace")
    cleaned = ANSI_RE.sub("", text)
    return [line for line in cleaned.splitlines()]


async def fetch_container_logs(container_id: str, tail: int = 100) -> dict[str, Any]:
    target = next(
        (c for c in _containers_cache if c["id"] == container_id or c["name"] == container_id),
        None,
    )
    if not target:
        return {"ok": False, "error": "Container not found", "id": container_id, "name": "", "lines": []}

    sock = settings.docker_socket
    if not os.path.exists(sock):
        return {"ok": False, "error": f"Docker socket unavailable: {sock}", "id": target["id"], "name": target["name"], "lines": []}

    safe_tail = max(10, min(500, int(tail)))
    transport = httpx.AsyncHTTPTransport(uds=sock)
    try:
        async with httpx.AsyncClient(transport=transport, timeout=8.0) as client:
            resp = await client.get(
                f"http://docker/containers/{target['id']}/logs",
                params={"stdout": "1", "stderr": "1", "tail": str(safe_tail), "timestamps": "1"},
            )
            if resp.status_code != 200:
                return {
                    "ok": False,
                    "error": f"Docker API HTTP {resp.status_code}",
                    "id": target["id"],
                    "name": target["name"],
                    "lines": [],
                }
            lines = _decode_docker_logs(resp.content)
            return {"ok": True, "error": "", "id": target["id"], "name": target["name"], "lines": lines[-safe_tail:]}
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Log fetch failed: {exc.__class__.__name__}",
            "id": target["id"],
            "name": target["name"],
            "lines": [],
        }


def get_cached_containers() -> dict[str, Any]:
    return {
        "available": _docker_status["available"],
        "error": _docker_status["error"],
        "last_poll": _docker_status["last_poll"],
        "containers": list(_containers_cache),
    }


def _calc_cpu_pct(stats: dict[str, Any]) -> float:
    try:
        cpu_delta = stats["cpu_stats"]["cpu_usage"]["total_usage"] - stats["precpu_stats"]["cpu_usage"]["total_usage"]
        sys_delta = stats["cpu_stats"]["system_cpu_usage"] - stats["precpu_stats"]["system_cpu_usage"]
        online_cpus = stats["cpu_stats"].get("online_cpus") or len(
            stats["cpu_stats"]["cpu_usage"].get("percpu_usage") or [1]
        )
        if sys_delta > 0 and cpu_delta > 0:
            return round((cpu_delta / sys_delta) * online_cpus * 100.0, 2)
    except Exception:
        pass
    return 0.0


def _calc_mem_mb(stats: dict[str, Any]) -> tuple[float, float]:
    try:
        mem = stats.get("memory_stats") or {}
        usage = float(mem.get("usage") or 0.0)
        sub_stats = mem.get("stats") or {}
        cache = float(sub_stats.get("inactive_file") or sub_stats.get("cache") or 0.0)
        used = max(0.0, usage - cache) / (1024 * 1024)
        limit = float(mem.get("limit") or 0.0) / (1024 * 1024)
        return round(used, 1), round(limit, 1)
    except Exception:
        return 0.0, 0.0


async def _fetch_stats(client: httpx.AsyncClient, cid: str, sem: asyncio.Semaphore) -> tuple[float, float, float]:
    async with sem:
        try:
            resp = await client.get(f"http://docker/containers/{cid}/stats", params={"stream": "false"})
            if resp.status_code == 200:
                st = resp.json()
                cpu = _calc_cpu_pct(st)
                mem_used, mem_limit = _calc_mem_mb(st)
                return cpu, mem_used, mem_limit
        except Exception:
            pass
    return 0.0, 0.0, 0.0


async def poll_docker_once() -> None:
    global _containers_cache, _docker_status
    sock = settings.docker_socket
    if not os.path.exists(sock):
        _docker_status = {"available": False, "error": f"Socket not found: {sock}", "last_poll": int(time.time())}
        return

    transport = httpx.AsyncHTTPTransport(uds=sock)
    try:
        async with httpx.AsyncClient(transport=transport, timeout=8.0) as client:
            resp = await client.get("http://docker/containers/json", params={"all": "1"})
            if resp.status_code != 200:
                _docker_status = {
                    "available": False,
                    "error": f"Docker API HTTP {resp.status_code}",
                    "last_poll": int(time.time()),
                }
                return
            raw_list = resp.json()

            sem = asyncio.Semaphore(4)
            running_ids = [c["Id"] for c in raw_list if (c.get("State") or "").lower() == "running"]
            stats_results = await asyncio.gather(*[_fetch_stats(client, cid, sem) for cid in running_ids])
            stats_map = dict(zip(running_ids, stats_results))

            now = int(time.time())
            db = await get_db()
            items: list[dict[str, Any]] = []
            for c in raw_list:
                cid = c["Id"]
                names = c.get("Names") or []
                name = names[0].lstrip("/") if names else cid[:12]
                state = (c.get("State") or "unknown").lower()
                status_text = c.get("Status") or state
                image = c.get("Image") or ""
                created = int(c.get("Created") or now)
                cpu_pct, mem_mb, mem_limit_mb = stats_map.get(cid, (0.0, 0.0, 0.0))

                items.append(
                    {
                        "id": cid[:12],
                        "name": name,
                        "image": image,
                        "state": state,
                        "status": status_text,
                        "cpu_pct": cpu_pct,
                        "mem_mb": mem_mb,
                        "mem_limit_mb": mem_limit_mb,
                        "created": created,
                    }
                )

                prev = _prev_states.get(name)
                if name != "homelab-netmon":
                    await alert_manager.record_container_state(db, name, state, prev)
                    # Restart loop detection (rolling 15 min window)
                    now_mono = time.monotonic()
                    if state == "restarting" or (prev == "running" and state != "running"):
                        hist = _restart_history.setdefault(name, [])
                        hist.append(now_mono)
                        hist = [t for t in hist if now_mono - t <= 900]
                        _restart_history[name] = hist
                        if len(hist) == 2:
                            await alert_manager.emit_event(
                                db,
                                severity="warning",
                                source=f"container:{name}:restart",
                                title=f"Container {name} restart loop",
                                detail=f"Restarted or stopped {len(hist)} times in the last 15 minutes.",
                            )
                    # Memory pressure alert (1h cooldown)
                    high_mem = (
                        (mem_limit_mb > 0 and mem_limit_mb <= 4096 and (mem_mb / mem_limit_mb) >= 0.88)
                        or mem_mb >= 1500.0
                    )
                    if state == "running" and high_mem:
                        last_ma = _mem_alert_cooldown.get(name, 0.0)
                        if (now_mono - last_ma) >= 3600:
                            _mem_alert_cooldown[name] = now_mono
                            pct_txt = f" ({(mem_mb / mem_limit_mb * 100):.0f}% of cap)" if mem_limit_mb > 0 else ""
                            await alert_manager.emit_event(
                                db,
                                severity="warning",
                                source=f"container:{name}:mem",
                                title=f"High memory usage on {name}",
                                detail=f"Using {mem_mb:.0f} MB{pct_txt}.",
                            )
                _prev_states[name] = state

            # Sort: problematic first, then running alphabetically
            order = {"restarting": 0, "dead": 1, "exited": 2, "paused": 3, "created": 4, "running": 5}
            items.sort(key=lambda x: (order.get(x["state"], 6), x["name"].lower()))

            _containers_cache = items
            _docker_status = {"available": True, "error": "", "last_poll": now}
            await hub.broadcast(
                "telemetry",
                {"type": "containers", "ts": now, "containers": items, "available": True},
            )
    except Exception as exc:
        logger.debug("Docker poll error: %s", exc)
        _docker_status = {
            "available": False,
            "error": f"Docker socket error: {exc.__class__.__name__}",
            "last_poll": int(time.time()),
        }


async def docker_loop() -> None:
    await asyncio.sleep(2)
    while True:
        try:
            await poll_docker_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Docker monitor loop error: %s", exc)
        await asyncio.sleep(max(10, settings.docker_poll_sec))
