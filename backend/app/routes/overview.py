from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect

from ..auth import extract_session_from_ws, get_current_user
from ..config import settings
from ..db import get_db, get_setting
from ..workers.adguard import get_adguard_status
from ..workers.alerts import alert_manager
from ..workers.bandwidth import bandwidth_monitor
from ..workers.docker_mon import fetch_container_logs, get_cached_containers
from ..workers.host_vitals import get_host_vitals
from ..workers.isp import get_isp_snapshot, isp_monitor, refresh_isp_now
from ..workers.speedtest import (
    get_latest_speedtest,
    get_speedtest_history,
    get_speedtest_status,
    poll_speedtest_once,
)
from ..ws_manager import hub

router = APIRouter(tags=["overview"])

RANGE_SECONDS = {
    "15m": 900,
    "1h": 3600,
    "6h": 21600,
    "24h": 86400,
    "7d": 604800,
}


@router.get("/api/health")
async def health():
    return {"status": "ok", "ts": int(time.time())}


@router.get("/api/overview")
async def overview(_: dict = Depends(get_current_user)):
    db = await get_db()

    # Device counts
    async with db.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN is_online = 1 THEN 1 ELSE 0 END) AS online,
            SUM(CASE WHEN is_known = 0 THEN 1 ELSE 0 END) AS unknown_count
        FROM devices
        """
    ) as cur:
        dev_row = dict(await cur.fetchone())

    # Unread events count
    async with db.execute(
        "SELECT COUNT(*) AS c FROM events WHERE acknowledged = 0 AND dismissed = 0"
    ) as cur:
        unread_events = (await cur.fetchone())["c"]

    # Latest DNS stats snapshot
    async with db.execute(
        "SELECT * FROM dns_stats_snapshots ORDER BY ts DESC LIMIT 1"
    ) as cur:
        dns_row = await cur.fetchone()

    dns_stats: dict[str, Any] = {
        "queries": 0,
        "blocked": 0,
        "blocked_pct": 0.0,
        "avg_ms": 0.0,
    }
    if dns_row:
        q = int(dns_row["num_dns_queries"] or 0)
        b = int(dns_row["num_blocked_filtering"] or 0)
        dns_stats = {
            "queries": q,
            "blocked": b,
            "blocked_pct": round((b / q * 100.0) if q > 0 else 0.0, 1),
            "avg_ms": round(float(dns_row["avg_processing_time"] or 0.0) * 1000.0, 1),
        }
    else:
        # Fallback to local activity_log ratio if AdGuard stats haven't populated yet
        async with db.execute(
            """
            SELECT SUM(hits) AS total,
                   SUM(CASE WHEN status = 'blocked' THEN hits ELSE 0 END) AS blocked
            FROM activity_log
            WHERE ts >= ?
            """,
            (int(time.time()) - 86400,),
        ) as cur:
            ar = await cur.fetchone()
            if ar and ar["total"]:
                q = int(ar["total"])
                b = int(ar["blocked"] or 0)
                dns_stats = {
                    "queries": q,
                    "blocked": b,
                    "blocked_pct": round(b / q * 100.0, 1),
                    "avg_ms": 0.0,
                }

    # Latest telemetry sample per enabled target + 7-day uptime %
    now = int(time.time())
    since_7d = now - 604800
    async with db.execute(
        """
        SELECT t.id AS target_id, t.name, t.target, t.probe_type, t.role,
               s.ts, s.latency_ms, s.jitter_ms, s.packet_loss_pct, s.is_up, s.error,
               u.total_cnt AS samples_7d,
               u.up_cnt AS up_7d
        FROM ping_targets t
        LEFT JOIN telemetry_samples s ON s.id = (
            SELECT id FROM telemetry_samples WHERE target_id = t.id ORDER BY ts DESC LIMIT 1
        )
        LEFT JOIN (
            SELECT target_id, COUNT(*) AS total_cnt, SUM(CASE WHEN is_up = 1 THEN 1 ELSE 0 END) AS up_cnt
            FROM telemetry_samples
            WHERE ts >= ?
            GROUP BY target_id
        ) u ON u.target_id = t.id
        WHERE t.enabled = 1
        ORDER BY t.id ASC
        """,
        (since_7d,),
    ) as cur:
        latest_targets = []
        for r in await cur.fetchall():
            d = dict(r)
            tot = int(d.pop("samples_7d", 0) or 0)
            up_c = int(d.pop("up_7d", 0) or 0)
            d["samples_7d"] = tot
            d["uptime_7d_pct"] = round((up_c / tot) * 100.0, 2) if tot > 0 else None
            latest_targets.append(d)

    # Docker summary
    docker_info = get_cached_containers()
    containers = docker_info["containers"]
    c_running = sum(1 for c in containers if c["state"] == "running")
    c_issue = sum(1 for c in containers if c["state"] in ("restarting", "dead", "exited"))

    net_down, net_source = alert_manager.is_network_down()

    return {
        "ts": int(time.time()),
        "network_down": net_down,
        "network_down_source": net_source,
        "devices": {
            "total": int(dev_row["total"] or 0),
            "online": int(dev_row["online"] or 0),
            "unknown": int(dev_row["unknown_count"] or 0),
        },
        "dns": dns_stats,
        "adguard": get_adguard_status(),
        "targets": latest_targets,
        "docker": {
            "available": docker_info["available"],
            "error": docker_info["error"],
            "total": len(containers),
            "running": c_running,
            "issues": c_issue,
        },
        "bandwidth": bandwidth_monitor.get_overview_summary(),
        "isp": get_isp_snapshot(),
        "host": get_host_vitals(),
        "speedtest": await get_latest_speedtest(),
        "dns_bypass_count": len(bandwidth_monitor.get_dns_bypass_map()),
        "unread_events": int(unread_events or 0),
    }


@router.get("/api/telemetry")
async def telemetry(
    range_key: str = Query("1h", alias="range"),
    _: dict = Depends(get_current_user),
):
    seconds = RANGE_SECONDS.get(range_key, 3600)
    since = int(time.time()) - seconds
    db = await get_db()

    async with db.execute(
        "SELECT id, name, target, probe_type, role FROM ping_targets WHERE enabled = 1 ORDER BY id ASC"
    ) as cur:
        targets = [dict(r) for r in await cur.fetchall()]

    # Downsample buckets for longer ranges to keep payload small and chart crisp
    if seconds <= 3600:
        bucket = 0
    elif seconds <= 21600:
        bucket = 60
    elif seconds <= 86400:
        bucket = 300
    else:
        bucket = 1800

    series: dict[str, list[dict[str, Any]]] = {}
    for t in targets:
        tid = t["id"]
        if bucket == 0:
            async with db.execute(
                """
                SELECT ts, latency_ms, jitter_ms, packet_loss_pct, is_up
                FROM telemetry_samples
                WHERE target_id = ? AND ts >= ?
                ORDER BY ts ASC
                LIMIT 600
                """,
                (tid, since),
            ) as cur:
                pts = [dict(r) for r in await cur.fetchall()]
        else:
            async with db.execute(
                """
                SELECT (ts / ?) * ? AS ts,
                       ROUND(AVG(latency_ms), 2) AS latency_ms,
                       ROUND(AVG(jitter_ms), 2) AS jitter_ms,
                       ROUND(AVG(packet_loss_pct), 1) AS packet_loss_pct,
                       MIN(is_up) AS is_up
                FROM telemetry_samples
                WHERE target_id = ? AND ts >= ?
                GROUP BY ts / ?
                ORDER BY ts ASC
                LIMIT 600
                """,
                (bucket, bucket, tid, since, bucket),
            ) as cur:
                pts = [dict(r) for r in await cur.fetchall()]
        series[str(tid)] = pts

    return {"range": range_key, "since": since, "targets": targets, "series": series}


@router.get("/api/containers")
async def containers(_: dict = Depends(get_current_user)):
    return get_cached_containers()


@router.get("/api/containers/{container_id}/logs")
async def container_logs(
    container_id: str,
    tail: int = Query(100, ge=10, le=500),
    _: dict = Depends(get_current_user),
):
    res = await fetch_container_logs(container_id, tail=tail)
    if not res.get("ok"):
        raise HTTPException(status_code=404 if res.get("error") == "Container not found" else 502, detail=res.get("error"))
    return res


@router.get("/api/host/vitals")
async def host_vitals(_: dict = Depends(get_current_user)):
    return get_host_vitals()


@router.get("/api/speedtest")
async def speedtest_results(
    limit: int = Query(30, ge=1, le=200),
    _: dict = Depends(get_current_user),
):
    db = await get_db()
    try:
        cap = int(await get_setting(db, "wan_capacity_mbps", str(settings.wan_capacity_mbps)))
    except ValueError:
        cap = settings.wan_capacity_mbps
    return {
        "status": get_speedtest_status(),
        "latest": await get_latest_speedtest(),
        "results": await get_speedtest_history(limit=limit),
        "capacity_mbps": cap,
    }


@router.post("/api/speedtest/refresh")
async def speedtest_refresh(_: dict = Depends(get_current_user)):
    status = await poll_speedtest_once()
    db = await get_db()
    try:
        cap = int(await get_setting(db, "wan_capacity_mbps", str(settings.wan_capacity_mbps)))
    except ValueError:
        cap = settings.wan_capacity_mbps
    return {
        "status": status,
        "latest": await get_latest_speedtest(),
        "results": await get_speedtest_history(limit=30),
        "capacity_mbps": cap,
    }


@router.get("/api/isp")
async def get_isp(_: dict = Depends(get_current_user)):
    return {
        "isp": get_isp_snapshot(),
        "history": await isp_monitor.get_history(limit=10),
    }


@router.post("/api/isp/refresh")
async def post_isp_refresh(_: dict = Depends(get_current_user)):
    snap = await refresh_isp_now()
    return {
        "isp": snap,
        "history": await isp_monitor.get_history(limit=10),
    }


@router.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket):
    if not extract_session_from_ws(ws):
        await ws.close(code=1008, reason="Authentication required")
        return
    await hub.connect("telemetry", ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect("telemetry", ws)
