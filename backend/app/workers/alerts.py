from __future__ import annotations

import time
from typing import Optional

import aiosqlite

from ..db import get_setting
from ..ws_manager import hub


class AlertManager:
    """Handles event creation, N-failure debouncing, and gateway/ISP dependency suppression."""

    def __init__(self) -> None:
        self._fail_counts: dict[str, int] = {}
        self._ok_counts: dict[str, int] = {}
        self._in_alert: dict[str, bool] = {}
        self._target_roles: dict[str, str] = {}
        self._target_failed: dict[str, bool] = {}
        self._gateway_down_active: bool = False
        self._isp_down_active: bool = False

    async def emit_event(
        self,
        db: aiosqlite.Connection,
        severity: str,
        source: str,
        title: str,
        detail: str = "",
        suppressed_by: str = "",
    ) -> dict:
        now = int(time.time())
        cur = await db.execute(
            """
            INSERT INTO events (ts, severity, source, title, detail, suppressed_by, acknowledged, dismissed)
            VALUES (?, ?, ?, ?, ?, ?, 0, 0)
            """,
            (now, severity, source, title, detail, suppressed_by),
        )
        await db.commit()
        event_id = cur.lastrowid
        payload = {
            "id": event_id,
            "ts": now,
            "severity": severity,
            "source": source,
            "title": title,
            "detail": detail,
            "suppressed_by": suppressed_by,
            "acknowledged": 0,
            "dismissed": 0,
        }
        await hub.broadcast("events", {"type": "event", "event": payload})
        return payload

    def register_target_role(self, key: str, role: str) -> None:
        self._target_roles[key] = role

    def is_network_down(self) -> tuple[bool, str]:
        if self._gateway_down_active:
            return True, "gateway"
        if self._isp_down_active:
            return True, "isp"
        return False, ""

    async def record_target_batch(
        self,
        db: aiosqlite.Connection,
        results: list[dict],
    ) -> None:
        """
        Evaluate a complete batch of ping/http/tcp target probes with dependency-aware suppression.
        Each item in results: {key, name, target, role, is_up, error}
        """
        try:
            threshold = max(1, int(await get_setting(db, "alert_failure_threshold", "3")))
        except ValueError:
            threshold = 3

        for item in results:
            key = item["key"]
            self._target_roles[key] = item["role"]
            if item["is_up"]:
                self._fail_counts[key] = 0
                self._ok_counts[key] = self._ok_counts.get(key, 0) + 1
                if self._ok_counts[key] >= 2:
                    self._target_failed[key] = False
            else:
                self._ok_counts[key] = 0
                self._fail_counts[key] = self._fail_counts.get(key, 0) + 1
                if self._fail_counts[key] >= threshold:
                    self._target_failed[key] = True

        gateway_items = [r for r in results if r["role"] == "gateway"]
        isp_items = [r for r in results if r["role"] == "isp"]

        gw_down = bool(gateway_items) and all(self._target_failed.get(r["key"], False) for r in gateway_items)
        isp_down = (
            not gw_down
            and bool(isp_items)
            and all(self._target_failed.get(r["key"], False) for r in isp_items)
        )

        # Gateway state transitions
        if gw_down and not self._gateway_down_active:
            self._gateway_down_active = True
            self._isp_down_active = False
            names = ", ".join(r["name"] for r in gateway_items)
            await self.emit_event(
                db,
                severity="critical",
                source="gateway",
                title="Local Gateway Down",
                detail=f"Lost connectivity to {names} after {threshold} consecutive failures. Downstream alerts suppressed.",
            )
        elif not gw_down and self._gateway_down_active:
            self._gateway_down_active = False
            await self.emit_event(
                db,
                severity="info",
                source="gateway",
                title="Local Gateway Recovered",
                detail="Reachability to the local gateway has been restored.",
            )

        # ISP state transitions (only when gateway itself is reachable)
        if isp_down and not self._isp_down_active:
            self._isp_down_active = True
            targets = ", ".join(r["target"] for r in isp_items)
            await self.emit_event(
                db,
                severity="critical",
                source="isp",
                title="Internet / ISP Link Down",
                detail=f"All external probes ({targets}) failed {threshold} consecutive times. Per-service alerts suppressed.",
            )
        elif not isp_down and self._isp_down_active and not gw_down:
            self._isp_down_active = False
            await self.emit_event(
                db,
                severity="info",
                source="isp",
                title="Internet / ISP Link Recovered",
                detail="External DNS probes are responding again.",
            )

        # Individual non-suppressed targets
        suppressed_by = "gateway" if gw_down else ("isp" if isp_down else "")
        for item in results:
            key = item["key"]
            role = item["role"]
            if role == "gateway":
                continue
            if suppressed_by and role in ("isp", "service"):
                continue

            is_failed = self._target_failed.get(key, False)
            was_in_alert = self._in_alert.get(key, False)

            if is_failed and not was_in_alert:
                self._in_alert[key] = True
                err = item.get("error") or "Probe timeout"
                await self.emit_event(
                    db,
                    severity="critical" if role == "isp" else "warning",
                    source=f"target:{item['target']}",
                    title=f"{item['name']} unreachable",
                    detail=f"{item['target']} failed {threshold} consecutive checks ({err}).",
                )
            elif not is_failed and was_in_alert and self._ok_counts.get(key, 0) >= 2:
                self._in_alert[key] = False
                await self.emit_event(
                    db,
                    severity="info",
                    source=f"target:{item['target']}",
                    title=f"{item['name']} recovered",
                    detail=f"{item['target']} is responding normally again.",
                )

    async def record_container_state(
        self,
        db: aiosqlite.Connection,
        container_name: str,
        state: str,
        prev_state: Optional[str],
    ) -> None:
        key = f"container:{container_name}"
        healthy = state == "running"
        threshold = 2

        if healthy:
            self._fail_counts[key] = 0
            self._ok_counts[key] = self._ok_counts.get(key, 0) + 1
            if self._in_alert.get(key, False) and self._ok_counts[key] >= 2:
                self._in_alert[key] = False
                await self.emit_event(
                    db,
                    severity="info",
                    source=key,
                    title=f"Container {container_name} running",
                    detail=f"{container_name} returned to running state.",
                )
            return

        # Only alert on previously running containers or restarting loops
        if prev_state is None and state in ("exited", "created", "dead"):
            return

        self._ok_counts[key] = 0
        self._fail_counts[key] = self._fail_counts.get(key, 0) + 1
        if self._fail_counts[key] >= threshold and not self._in_alert.get(key, False):
            self._in_alert[key] = True
            sev = "warning" if state == "restarting" else "critical"
            await self.emit_event(
                db,
                severity=sev,
                source=key,
                title=f"Container {container_name} is {state}",
                detail=f"Docker reported {container_name} in '{state}' state.",
            )


alert_manager = AlertManager()
