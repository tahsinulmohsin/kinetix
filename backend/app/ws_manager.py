from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket


class BroadcastHub:
    def __init__(self) -> None:
        self._channels: dict[str, set[WebSocket]] = {
            "activity": set(),
            "telemetry": set(),
            "events": set(),
        }
        self._lock = asyncio.Lock()

    async def connect(self, channel: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._channels.setdefault(channel, set()).add(ws)

    async def disconnect(self, channel: str, ws: WebSocket) -> None:
        async with self._lock:
            self._channels.get(channel, set()).discard(ws)

    async def broadcast(self, channel: str, payload: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._channels.get(channel, set()))
        if not clients:
            return
        message = json.dumps(payload, separators=(",", ":"))
        dead: list[WebSocket] = []
        for ws in clients:
            try:
                await asyncio.wait_for(ws.send_text(message), timeout=2.0)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                ch = self._channels.get(channel, set())
                for ws in dead:
                    ch.discard(ws)

    def client_count(self, channel: str) -> int:
        return len(self._channels.get(channel, set()))


hub = BroadcastHub()
