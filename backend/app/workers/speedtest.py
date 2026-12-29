from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any, Optional

import aiosqlite
import httpx

from ..db import get_db, get_setting

logger = logging.getLogger("netmon.speedtest")

_status: dict[str, Any] = {
    "state": "initializing",
    "message": "Waiting for first poll",
    "url": "http://127.0.0.1:5454",
    "last_poll": None,
    "last_success": None,
}


def get_speedtest_status() -> dict[str, Any]:
    return dict(_status)


def _parse_iso_ts(val: Any) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    if isinstance(val, str) and val:
        try:
            iso = val.replace("Z", "+00:00")
            if "." in iso:
                head, tail = iso.split(".", 1)
                for sep in ("+", "-"):
                    if sep in tail:
                        frac, tz = tail.split(sep, 1)
                        iso = f"{head}.{frac[:6]}{sep}{tz}"
                        break
            return int(datetime.fromisoformat(iso).timestamp())
        except Exception:
            pass
    return int(time.time())


def _to_mbps(item: dict[str, Any], kind: str) -> float:
    bits_key = f"{kind}_bits"
    if bits_key in item and item[bits_key] is not None:
        try:
            return round(float(item[bits_key]) / 1_000_000.0, 2)
        except Exception:
            pass
    raw = item.get(kind)
    if raw is None:
        return 0.0
    try:
        val = float(raw)
    except Exception:
        return 0.0
    # Speedtest Tracker v0 returns Mbps directly; v1 may return bytes/s (>10000)
    if val > 10000.0:
        return round((val * 8.0) / 1_000_000.0, 2)
    return round(val, 2)


def _normalize_row(item: dict[str, Any]) -> Optional[dict[str, Any]]:
    remote_id = item.get("id")
    if remote_id is None:
        return None
    try:
        rid = int(remote_id)
    except Exception:
        return None
    server = item.get("server") if isinstance(item.get("server"), dict) else {}
    data = item.get("data") if isinstance(item.get("data"), dict) else {}
    server_name = str(item.get("server_name") or server.get("name") or data.get("server", {}).get("name") or "").strip()
    server_host = str(item.get("server_host") or server.get("host") or data.get("server", {}).get("host") or "").strip()
    result_url = str(item.get("url") or data.get("result", {}).get("url") or "").strip()
    try:
        ping_ms = round(float(item.get("ping") or 0.0), 2)
    except Exception:
        ping_ms = 0.0
    status_str = str(item.get("status") or "").lower()
    failed = 1 if (item.get("failed") or status_str == "failed") else 0
    scheduled = 1 if item.get("scheduled", True) else 0
    ts = _parse_iso_ts(item.get("created_at") or item.get("updated_at"))
    return {
        "remote_id": rid,
        "ts": ts,
        "download_mbps": _to_mbps(item, "download"),
        "upload_mbps": _to_mbps(item, "upload"),
        "ping_ms": ping_ms,
        "server_name": server_name[:120],
        "server_host": server_host[:160],
        "result_url": result_url[:300],
        "failed": failed,
        "scheduled": scheduled,
    }


async def _upsert_results(db: aiosqlite.Connection, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    await db.executemany(
        """
        INSERT INTO speedtest_results (
            remote_id, ts, download_mbps, upload_mbps, ping_ms,
            server_name, server_host, result_url, failed, scheduled
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(remote_id) DO UPDATE SET
            ts = excluded.ts,
            download_mbps = excluded.download_mbps,
            upload_mbps = excluded.upload_mbps,
            ping_ms = excluded.ping_ms,
            server_name = excluded.server_name,
            server_host = excluded.server_host,
            result_url = excluded.result_url,
            failed = excluded.failed,
            scheduled = excluded.scheduled
        """,
        [
            (
                r["remote_id"],
                r["ts"],
                r["download_mbps"],
                r["upload_mbps"],
                r["ping_ms"],
                r["server_name"],
                r["server_host"],
                r["result_url"],
                r["failed"],
                r["scheduled"],
            )
            for r in rows
        ],
    )
    await db.commit()
    return len(rows)


async def poll_speedtest_once() -> dict[str, Any]:
    db = await get_db()
    url = (await get_setting(db, "speedtest_url", "http://127.0.0.1:5454")).strip().rstrip("/")
    token = (await get_setting(db, "speedtest_token", "")).strip()
    now = int(time.time())
    _status["last_poll"] = now
    _status["url"] = url

    if not url:
        _status["state"] = "unconfigured"
        _status["message"] = "Speedtest Tracker URL not configured"
        return get_speedtest_status()

    collected: list[dict[str, Any]] = []
    errors: list[str] = []

    async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
        # Public /api/speedtest/latest endpoint (works without token)
        try:
            resp = await client.get(f"{url}/api/speedtest/latest", headers={"Accept": "application/json"})
            if resp.status_code == 200:
                payload = resp.json()
                raw = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(raw, dict):
                    norm = _normalize_row(raw)
                    if norm:
                        collected.append(norm)
            elif resp.status_code in (401, 403, 302):
                errors.append(f"latest endpoint HTTP {resp.status_code}")
            elif resp.status_code != 404:
                errors.append(f"latest endpoint HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"Cannot reach {url}: {exc.__class__.__name__}")

        # Optional authenticated v1 history endpoint
        if token:
            try:
                resp_v1 = await client.get(
                    f"{url}/api/v1/results",
                    params={"per_page": 50},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
                if resp_v1.status_code == 200:
                    payload = resp_v1.json()
                    items = payload.get("data") if isinstance(payload, dict) else None
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict):
                                norm = _normalize_row(item)
                                if norm:
                                    collected.append(norm)
                else:
                    errors.append(f"v1 history HTTP {resp_v1.status_code}")
            except Exception as exc:
                errors.append(f"v1 history error: {exc.__class__.__name__}")

    if collected:
        # Deduplicate by remote_id
        dedup = {r["remote_id"]: r for r in collected}
        count = await _upsert_results(db, list(dedup.values()))
        _status["state"] = "connected"
        _status["last_success"] = now
        _status["message"] = f"Synced {count} result{'s' if count != 1 else ''}"
    elif errors:
        _status["state"] = "unreachable" if "Cannot reach" in errors[0] else "error"
        _status["message"] = errors[0]
    else:
        _status["state"] = "connected"
        _status["last_success"] = now
        _status["message"] = "Connected (no results yet)"

    return get_speedtest_status()


async def get_latest_speedtest() -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM speedtest_results ORDER BY ts DESC, id DESC LIMIT 1"
    ) as cur:
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_speedtest_history(limit: int = 30) -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM speedtest_results ORDER BY ts DESC, id DESC LIMIT ?",
        (max(1, min(200, limit)),),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def speedtest_loop() -> None:
    await asyncio.sleep(3)
    while True:
        try:
            await poll_speedtest_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Speedtest loop error: %s", exc)
        await asyncio.sleep(300)
