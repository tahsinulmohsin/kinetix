from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import settings
from ..db import get_db, get_setting
from ..ws_manager import hub
from .alerts import alert_manager

logger = logging.getLogger("netmon.telemetry")

_last_prune_ts = 0.0

PING_LOSS_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+packet\s+loss")
PING_RTT_RE = re.compile(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms")


async def probe_icmp(host: str, count: int = 3) -> dict[str, Any]:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ping",
            "-c",
            str(count),
            "-i",
            "0.2",
            "-W",
            "1",
            host,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=count + 4.0)
        out = stdout.decode("utf-8", errors="ignore")
        loss_m = PING_LOSS_RE.search(out)
        rtt_m = PING_RTT_RE.search(out)
        loss = float(loss_m.group(1)) if loss_m else 100.0
        if rtt_m:
            avg_ms = float(rtt_m.group(2))
            jitter_ms = float(rtt_m.group(4))
            is_up = loss < 100.0
            return {
                "latency_ms": round(avg_ms, 2),
                "jitter_ms": round(jitter_ms, 2),
                "packet_loss_pct": round(loss, 1),
                "is_up": is_up,
                "error": "" if is_up else "100% packet loss",
            }
        return {
            "latency_ms": None,
            "jitter_ms": None,
            "packet_loss_pct": 100.0,
            "is_up": False,
            "error": (stderr.decode("utf-8", errors="ignore").strip() or "No reply")[:120],
        }
    except Exception as exc:
        return {
            "latency_ms": None,
            "jitter_ms": None,
            "packet_loss_pct": 100.0,
            "is_up": False,
            "error": str(exc)[:120],
        }


async def probe_http(url: str) -> dict[str, Any]:
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=3.5, follow_redirects=False, verify=False) as client:
            resp = await client.get(url)
        elapsed_ms = (time.monotonic() - start) * 1000.0
        # 401/403 means the HTTP service is alive and responding (e.g., AdGuard Home)
        is_up = resp.status_code < 500
        return {
            "latency_ms": round(elapsed_ms, 2),
            "jitter_ms": 0.0,
            "packet_loss_pct": 0.0 if is_up else 100.0,
            "is_up": is_up,
            "error": "" if is_up else f"HTTP {resp.status_code}",
        }
    except Exception as exc:
        return {
            "latency_ms": None,
            "jitter_ms": None,
            "packet_loss_pct": 100.0,
            "is_up": False,
            "error": exc.__class__.__name__,
        }


async def probe_tcp(target: str) -> dict[str, Any]:
    if "://" in target:
        parsed = urlparse(target)
        host = parsed.hostname or target
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    elif ":" in target:
        host, port_s = target.rsplit(":", 1)
        port = int(port_s)
    else:
        host, port = target, 80

    start = time.monotonic()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=3.0)
        elapsed_ms = (time.monotonic() - start) * 1000.0
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return {
            "latency_ms": round(elapsed_ms, 2),
            "jitter_ms": 0.0,
            "packet_loss_pct": 0.0,
            "is_up": True,
            "error": "",
        }
    except Exception as exc:
        return {
            "latency_ms": None,
            "jitter_ms": None,
            "packet_loss_pct": 100.0,
            "is_up": False,
            "error": exc.__class__.__name__,
        }


async def _run_probe(row: dict[str, Any]) -> dict[str, Any]:
    ptype = row["probe_type"]
    target = row["target"]
    if ptype == "http":
        res = await probe_http(target)
    elif ptype == "tcp":
        res = await probe_tcp(target)
    else:
        res = await probe_icmp(target, count=3)
    return {
        "target_id": row["id"],
        "key": f"target:{row['id']}",
        "name": row["name"],
        "target": target,
        "probe_type": ptype,
        "role": row["role"],
        **res,
    }


async def prune_old_metrics() -> None:
    global _last_prune_ts
    now_mono = time.monotonic()
    if now_mono - _last_prune_ts < 3600:
        return
    _last_prune_ts = now_mono
    db = await get_db()
    try:
        days = max(1, int(await get_setting(db, "metrics_retention_days", str(settings.metrics_retention_days))))
    except ValueError:
        days = settings.metrics_retention_days
    cutoff = int(time.time()) - days * 86400
    hourly_cutoff = int(time.time()) - max(90, days) * 86400
    await db.execute("DELETE FROM telemetry_samples WHERE ts < ?", (cutoff,))
    await db.execute("DELETE FROM dns_stats_snapshots WHERE ts < ?", (cutoff,))
    await db.execute("DELETE FROM activity_log WHERE ts < ?", (cutoff,))
    await db.execute("DELETE FROM bandwidth_samples WHERE ts < ?", (cutoff,))
    await db.execute("DELETE FROM bandwidth_hourly WHERE hour_ts < ?", (hourly_cutoff,))
    await db.execute("DELETE FROM device_bandwidth_hourly WHERE hour_ts < ?", (hourly_cutoff,))
    await db.commit()
    logger.info("Pruned telemetry records older than %d days", days)


async def telemetry_loop() -> None:
    await asyncio.sleep(1)
    while True:
        try:
            db = await get_db()
            async with db.execute(
                "SELECT id, name, target, probe_type, role FROM ping_targets WHERE enabled = 1 ORDER BY id ASC"
            ) as cur:
                targets = [dict(r) for r in await cur.fetchall()]

            if targets:
                results = await asyncio.gather(*[_run_probe(t) for t in targets])
                now = int(time.time())
                await db.executemany(
                    """
                    INSERT INTO telemetry_samples (ts, target_id, latency_ms, jitter_ms, packet_loss_pct, is_up, error)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            now,
                            r["target_id"],
                            r["latency_ms"],
                            r["jitter_ms"],
                            r["packet_loss_pct"],
                            1 if r["is_up"] else 0,
                            r["error"],
                        )
                        for r in results
                    ],
                )
                await db.commit()
                await alert_manager.record_target_batch(db, results)
                await hub.broadcast(
                    "telemetry",
                    {
                        "type": "telemetry_sample",
                        "ts": now,
                        "samples": [
                            {
                                "target_id": r["target_id"],
                                "name": r["name"],
                                "target": r["target"],
                                "role": r["role"],
                                "probe_type": r["probe_type"],
                                "latency_ms": r["latency_ms"],
                                "jitter_ms": r["jitter_ms"],
                                "packet_loss_pct": r["packet_loss_pct"],
                                "is_up": r["is_up"],
                                "error": r["error"],
                            }
                            for r in results
                        ],
                    },
                )

            await prune_old_metrics()
            try:
                interval = max(10, int(await get_setting(db, "ping_interval_sec", str(settings.ping_interval_sec))))
            except ValueError:
                interval = settings.ping_interval_sec
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Telemetry loop error: %s", exc)
            interval = 15
        await asyncio.sleep(interval)
