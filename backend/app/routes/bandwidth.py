from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth import get_current_user
from ..db import get_db
from ..workers.bandwidth import bandwidth_monitor
from ..workers.isp import get_isp_snapshot

router = APIRouter(tags=["bandwidth"])

RANGE_SECONDS = {
    "2m": 120,
    "15m": 900,
    "1h": 3600,
    "6h": 21600,
    "24h": 86400,
    "7d": 604800,
}

USAGE_SLABS = {
    "1h": (3600, "Last 1 hour", 300),
    "3h": (10800, "Last 3 hours", 900),
    "6h": (21600, "Last 6 hours", 1800),
    "12h": (43200, "Last 12 hours", 3600),
    "1d": (86400, "Last 1 day", 3600),
    "1w": (604800, "Last 1 week", 21600),
    "1m": (2592000, "Last 1 month", 86400),
}


def _choose_bucket(span_sec: int) -> int:
    if span_sec <= 3600:
        return 300
    if span_sec <= 10800:
        return 900
    if span_sec <= 21600:
        return 1800
    if span_sec <= 172800:
        return 3600
    if span_sec <= 604800:
        return 21600
    if span_sec <= 2592000:
        return 86400
    return 172800


@router.get("/api/bandwidth")
async def get_bandwidth(
    range_key: str = Query("2m", alias="range"),
    _: dict = Depends(get_current_user),
):
    snap = bandwidth_monitor.get_live_snapshot()
    now = int(time.time())
    seconds = RANGE_SECONDS.get(range_key, 120)
    since = now - seconds

    series: list[dict[str, Any]]
    if range_key == "2m":
        ring = bandwidth_monitor.get_ring_series()
        series = [p for p in ring if p["ts"] >= since] or ring[-60:]
    else:
        db = await get_db()
        if seconds <= 3600:
            bucket = 0
        elif seconds <= 21600:
            bucket = 60
        elif seconds <= 86400:
            bucket = 300
        else:
            bucket = 1800

        if bucket == 0:
            async with db.execute(
                """
                SELECT ts, down_bps, up_bps
                FROM bandwidth_samples
                WHERE ts >= ?
                ORDER BY ts ASC
                LIMIT 600
                """,
                (since,),
            ) as cur:
                series = [dict(r) for r in await cur.fetchall()]
        else:
            async with db.execute(
                """
                SELECT (ts / ?) * ? AS ts,
                       ROUND(AVG(down_bps)) AS down_bps,
                       ROUND(AVG(up_bps)) AS up_bps
                FROM bandwidth_samples
                WHERE ts >= ?
                GROUP BY ts / ?
                ORDER BY ts ASC
                LIMIT 600
                """,
                (bucket, bucket, since, bucket),
            ) as cur:
                series = [dict(r) for r in await cur.fetchall()]

    return {
        "range": range_key,
        "ts": now,
        "source": snap["source"],
        "router_status": snap["router_status"],
        "network": snap["network"],
        "series": series,
        "devices": snap["devices"],
    }


@router.get("/api/bandwidth/usage")
async def get_bandwidth_usage(
    slab: str = Query("1d"),
    start: Optional[int] = Query(None),
    end: Optional[int] = Query(None),
    _: dict = Depends(get_current_user),
):
    db = await get_db()
    now = int(time.time())
    snap = bandwidth_monitor.get_live_snapshot()
    isp_snap = get_isp_snapshot()
    pending_wan, pending_devs = bandwidth_monitor.get_pending_deltas()

    live_by_mac: dict[str, dict[str, Any]] = {}
    for ld in snap["devices"]:
        m = (ld.get("mac") or "").lower()
        if m:
            live_by_mac[m] = ld

    # 1. Whole router/host session
    if slab == "session":
        net = snap["network"]
        down_bytes = int(net["router_down_bytes"] or 0)
        up_bytes = int(net["router_up_bytes"] or 0)
        total_bytes = down_bytes + up_bytes
        uptime_sec = int(isp_snap.get("session_uptime_sec") or 0)
        connected_since = isp_snap.get("connected_since")
        start_ts = int(connected_since) if connected_since else max(0, now - uptime_sec)
        bucket_sec = _choose_bucket(max(3600, now - start_ts))

        async with db.execute(
            """
            SELECT (hour_ts / ?) * ? AS bts,
                   COALESCE(SUM(down_bytes), 0) AS down_bytes,
                   COALESCE(SUM(up_bytes), 0) AS up_bytes,
                   COALESCE(MAX(peak_down_bps), 0) AS peak_down_bps,
                   COALESCE(MAX(peak_up_bps), 0) AS peak_up_bps
            FROM bandwidth_hourly
            WHERE hour_ts >= ?
            GROUP BY bts
            ORDER BY bts ASC
            """,
            (bucket_sec, bucket_sec, (start_ts // 3600) * 3600),
        ) as cur:
            buckets = [
                {
                    "ts": r["bts"],
                    "down_bytes": r["down_bytes"],
                    "up_bytes": r["up_bytes"],
                    "peak_down_bps": r["peak_down_bps"],
                    "peak_up_bps": r["peak_up_bps"],
                }
                for r in await cur.fetchall()
            ]

        peak_down = max([int(b["peak_down_bps"]) for b in buckets], default=int(net["down_bps"]))
        peak_up = max([int(b["peak_up_bps"]) for b in buckets], default=int(net["up_bps"]))

        dev_rows = []
        denom = sum(int(d["router_down_bytes"]) + int(d["router_up_bytes"]) for d in snap["devices"]) or total_bytes
        for d in snap["devices"]:
            db_b = int(d["router_down_bytes"] or 0)
            ub_b = int(d["router_up_bytes"] or 0)
            tot = db_b + ub_b
            dev_rows.append(
                {
                    "mac": d["mac"],
                    "ip": d["ip"],
                    "name": d["name"],
                    "down_bytes": db_b,
                    "up_bytes": ub_b,
                    "total_bytes": tot,
                    "share_pct": round((tot / denom * 100.0) if denom > 0 else 0.0, 1),
                    "down_bps": int(d["down_bps"] or 0),
                    "up_bps": int(d["up_bps"] or 0),
                    "online": bool(d.get("online", False)),
                }
            )
        dev_rows.sort(key=lambda x: (x["total_bytes"], x["down_bps"] + x["up_bps"]), reverse=True)

        return {
            "slab": "session",
            "label": "Whole session",
            "start_ts": start_ts,
            "end_ts": now,
            "bucket_sec": bucket_sec,
            "source": snap["source"],
            "router_status": snap["router_status"],
            "session_uptime_sec": uptime_sec,
            "network": {
                "down_bytes": down_bytes,
                "up_bytes": up_bytes,
                "total_bytes": total_bytes,
                "avg_down_bps": int(down_bytes / max(1, uptime_sec)) if uptime_sec > 0 else 0,
                "avg_up_bps": int(up_bytes / max(1, uptime_sec)) if uptime_sec > 0 else 0,
                "peak_down_bps": max(peak_down, int(net["down_bps"])),
                "peak_up_bps": max(peak_up, int(net["up_bps"])),
            },
            "buckets": buckets,
            "devices": dev_rows,
        }

    # 2. Fixed time slab or custom range
    if slab == "custom":
        if start is None or end is None:
            raise HTTPException(status_code=400, detail="Custom range requires start and end timestamps")
        start_ts = int(start)
        end_ts = min(now + 60, int(end))
        if end_ts <= start_ts:
            raise HTTPException(status_code=400, detail="End time must be after start time")
        max_span = 90 * 86400
        if end_ts - start_ts > max_span:
            start_ts = end_ts - max_span
        span_sec = end_ts - start_ts
        bucket_sec = _choose_bucket(span_sec)
        label = "Custom range"
    elif slab in USAGE_SLABS:
        span_sec, label, bucket_sec = USAGE_SLABS[slab]
        end_ts = now
        start_ts = now - span_sec
    else:
        span_sec, label, bucket_sec = USAGE_SLABS["1d"]
        slab = "1d"
        end_ts = now
        start_ts = now - span_sec

    include_pending = end_ts >= (now - 30)
    use_high_res = start_ts >= (now - 7 * 86400)

    if use_high_res:
        async with db.execute(
            """
            SELECT COALESCE(SUM(down_delta_bytes), 0) AS d,
                   COALESCE(SUM(up_delta_bytes), 0) AS u,
                   COALESCE(MAX(down_bps), 0) AS pd,
                   COALESCE(MAX(up_bps), 0) AS pu
            FROM bandwidth_samples
            WHERE ts >= ? AND ts <= ?
            """,
            (start_ts, end_ts),
        ) as cur:
            nrow = await cur.fetchone()
        async with db.execute(
            """
            SELECT (ts / ?) * ? AS bts,
                   COALESCE(SUM(down_delta_bytes), 0) AS down_bytes,
                   COALESCE(SUM(up_delta_bytes), 0) AS up_bytes,
                   COALESCE(MAX(down_bps), 0) AS peak_down_bps,
                   COALESCE(MAX(up_bps), 0) AS peak_up_bps
            FROM bandwidth_samples
            WHERE ts >= ? AND ts <= ?
            GROUP BY bts
            ORDER BY bts ASC
            """,
            (bucket_sec, bucket_sec, start_ts, end_ts),
        ) as cur:
            buckets = [
                {
                    "ts": r["bts"],
                    "down_bytes": r["down_bytes"],
                    "up_bytes": r["up_bytes"],
                    "peak_down_bps": r["peak_down_bps"],
                    "peak_up_bps": r["peak_up_bps"],
                }
                for r in await cur.fetchall()
            ]
    else:
        h_start = (start_ts // 3600) * 3600
        async with db.execute(
            """
            SELECT COALESCE(SUM(down_bytes), 0) AS d,
                   COALESCE(SUM(up_bytes), 0) AS u,
                   COALESCE(MAX(peak_down_bps), 0) AS pd,
                   COALESCE(MAX(peak_up_bps), 0) AS pu
            FROM bandwidth_hourly
            WHERE hour_ts >= ? AND hour_ts <= ?
            """,
            (h_start, end_ts),
        ) as cur:
            nrow = await cur.fetchone()
        async with db.execute(
            """
            SELECT (hour_ts / ?) * ? AS bts,
                   COALESCE(SUM(down_bytes), 0) AS down_bytes,
                   COALESCE(SUM(up_bytes), 0) AS up_bytes,
                   COALESCE(MAX(peak_down_bps), 0) AS peak_down_bps,
                   COALESCE(MAX(peak_up_bps), 0) AS peak_up_bps
            FROM bandwidth_hourly
            WHERE hour_ts >= ? AND hour_ts <= ?
            GROUP BY bts
            ORDER BY bts ASC
            """,
            (bucket_sec, bucket_sec, h_start, end_ts),
        ) as cur:
            buckets = [
                {
                    "ts": r["bts"],
                    "down_bytes": r["down_bytes"],
                    "up_bytes": r["up_bytes"],
                    "peak_down_bps": r["peak_down_bps"],
                    "peak_up_bps": r["peak_up_bps"],
                }
                for r in await cur.fetchall()
            ]

    down_bytes = int(nrow["d"] or 0) + (pending_wan[0] if include_pending else 0)
    up_bytes = int(nrow["u"] or 0) + (pending_wan[1] if include_pending else 0)
    peak_down = int(nrow["pd"] or 0)
    peak_up = int(nrow["pu"] or 0)
    if include_pending:
        peak_down = max(peak_down, int(snap["network"]["down_bps"]))
        peak_up = max(peak_up, int(snap["network"]["up_bps"]))
    total_bytes = down_bytes + up_bytes

    # Per-device hourly totals merged with friendly device names + live speed
    h_start = (start_ts // 3600) * 3600
    async with db.execute(
        """
        SELECT LOWER(h.mac) AS mac,
               COALESCE(NULLIF(MAX(d.custom_name), ''), NULLIF(MAX(d.hostname), ''), NULLIF(MAX(h.name), ''), NULLIF(MAX(d.ip), ''), h.mac) AS name,
               COALESCE(NULLIF(MAX(d.ip), ''), MAX(h.ip), '') AS ip,
               COALESCE(SUM(h.down_bytes), 0) AS down_bytes,
               COALESCE(SUM(h.up_bytes), 0) AS up_bytes
        FROM device_bandwidth_hourly h
        LEFT JOIN devices d ON LOWER(d.mac) = LOWER(h.mac)
        WHERE h.hour_ts >= ? AND h.hour_ts <= ?
        GROUP BY LOWER(h.mac)
        """,
        (h_start, end_ts),
    ) as cur:
        db_dev_rows = [dict(r) for r in await cur.fetchall()]

    merged: dict[str, dict[str, Any]] = {}
    for r in db_dev_rows:
        mac = (r["mac"] or "").lower()
        live = live_by_mac.get(mac)
        merged[mac] = {
            "mac": mac,
            "ip": (live["ip"] if live and live.get("ip") else r["ip"]) or "",
            "name": (live["name"] if live and live.get("name") else r["name"]) or mac,
            "down_bytes": int(r["down_bytes"] or 0),
            "up_bytes": int(r["up_bytes"] or 0),
            "down_bps": int(live["down_bps"]) if (include_pending and live) else 0,
            "up_bps": int(live["up_bps"]) if (include_pending and live) else 0,
            "online": bool(live.get("online", False)) if live else False,
        }

    if include_pending:
        for mac, pinfo in pending_devs.items():
            mac_l = mac.lower()
            live = live_by_mac.get(mac_l)
            ex = merged.get(mac_l)
            if ex:
                ex["down_bytes"] += int(pinfo.get("down") or 0)
                ex["up_bytes"] += int(pinfo.get("up") or 0)
            else:
                merged[mac_l] = {
                    "mac": mac_l,
                    "ip": (live["ip"] if live and live.get("ip") else pinfo.get("ip", "")),
                    "name": (live["name"] if live and live.get("name") else pinfo.get("name", mac_l)),
                    "down_bytes": int(pinfo.get("down") or 0),
                    "up_bytes": int(pinfo.get("up") or 0),
                    "down_bps": int(live["down_bps"]) if live else 0,
                    "up_bps": int(live["up_bps"]) if live else 0,
                    "online": bool(live.get("online", False)) if live else False,
                }
        # Ensure currently online devices appear even if 0 bytes in this slab
        for mac_l, live in live_by_mac.items():
            if mac_l not in merged:
                merged[mac_l] = {
                    "mac": mac_l,
                    "ip": live.get("ip", ""),
                    "name": live.get("name", mac_l),
                    "down_bytes": 0,
                    "up_bytes": 0,
                    "down_bps": int(live.get("down_bps") or 0),
                    "up_bps": int(live.get("up_bps") or 0),
                    "online": bool(live.get("online", False)),
                }

    dev_list = list(merged.values())
    denom = sum(d["down_bytes"] + d["up_bytes"] for d in dev_list) or total_bytes
    for d in dev_list:
        tot = d["down_bytes"] + d["up_bytes"]
        d["total_bytes"] = tot
        d["share_pct"] = round((tot / denom * 100.0) if denom > 0 else 0.0, 1)

    dev_list.sort(key=lambda x: (x["total_bytes"], x["down_bps"] + x["up_bps"]), reverse=True)

    return {
        "slab": slab,
        "label": label,
        "start_ts": start_ts,
        "end_ts": end_ts,
        "bucket_sec": bucket_sec,
        "source": snap["source"],
        "router_status": snap["router_status"],
        "session_uptime_sec": int(isp_snap.get("session_uptime_sec") or 0),
        "network": {
            "down_bytes": down_bytes,
            "up_bytes": up_bytes,
            "total_bytes": total_bytes,
            "avg_down_bps": int(down_bytes / max(1, span_sec)),
            "avg_up_bps": int(up_bytes / max(1, span_sec)),
            "peak_down_bps": peak_down,
            "peak_up_bps": peak_up,
        },
        "buckets": buckets,
        "devices": dev_list,
    }
