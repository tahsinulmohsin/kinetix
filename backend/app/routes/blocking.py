from __future__ import annotations

import html
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from ..auth import get_current_user
from ..config import settings
from ..db import get_all_settings, get_db, get_setting, set_setting
from ..workers.adguard import (
    BLOCK_CATEGORIES,
    apply_adguard_scoped_domain_rule,
    clear_adguard_dns_cache,
    detect_host_lan_ipv6,
    ensure_homelab_exemption,
    get_adguard_client_policy,
    get_adguard_global_blocking,
    get_adguard_services_catalog,
    get_blocking_diagnostics,
    get_device_ipv6_addrs,
    get_homelab_exemption_status,
    is_protected_homelab_ip,
    normalize_block_domain,
    set_adguard_blocking_mode,
    set_adguard_client_policy,
    set_adguard_global_blocked_services,
    set_adguard_global_parental,
    set_adguard_global_safesearch,
    set_adguard_nsfw_blocklist,
)
from ..workers.alerts import alert_manager

router = APIRouter(tags=["blocking"])

ACCENT_STYLES = {
    "red": ("#e5484d", "rgba(229,72,77,0.14)", "rgba(229,72,77,0.35)"),
    "amber": ("#e5a93c", "rgba(229,169,60,0.14)", "rgba(229,169,60,0.35)"),
    "blue": ("#52a8ff", "rgba(82,168,255,0.14)", "rgba(82,168,255,0.35)"),
    "neutral": ("#ededed", "rgba(237,237,237,0.08)", "rgba(237,237,237,0.22)"),
}


class GlobalBlockingBody(BaseModel):
    parental_enabled: Optional[bool] = None
    nsfw_list_enabled: Optional[bool] = None
    safe_search_enabled: Optional[bool] = None
    blocked_services: Optional[list[str]] = None


class DeviceBlockingBody(BaseModel):
    parental_enabled: Optional[bool] = None
    safe_search_enabled: Optional[bool] = None
    blocked_services: Optional[list[str]] = None


class BlockedWebsiteCreateBody(BaseModel):
    domain: str
    scope: str = "global"
    device_id: Optional[int] = None
    reason: str = ""


class BlockPageUpdateBody(BaseModel):
    title: Optional[str] = None
    message: Optional[str] = None
    footer: Optional[str] = None
    accent: Optional[str] = None
    show_domain: Optional[bool] = None
    ip: Optional[str] = None
    ipv6: Optional[str] = None
    mode: Optional[str] = None


class HomelabExemptionBody(BaseModel):
    custom_ips: Optional[str] = None


def _is_local_host_header(host: str) -> bool:
    h = (host or "").strip().lower().split(":", 1)[0]
    return not h or h in ("localhost", "127.0.0.1", settings.gateway_ip) or h.startswith("192.168.") or h.startswith("10.") or h.startswith("172.")


async def _read_block_page_config(db) -> dict:
    raw = await get_all_settings(db)
    return {
        "title": raw.get("block_page_title") or "Access to this website is blocked",
        "message": raw.get("block_page_message") or "This domain is restricted by your network content policy.",
        "footer": raw.get("block_page_footer") or "Contact your network administrator if you believe this is a mistake.",
        "accent": raw.get("block_page_accent") if raw.get("block_page_accent") in ACCENT_STYLES else "red",
        "show_domain": str(raw.get("block_page_show_domain", "1")) != "0",
        "ip": raw.get("block_page_ip") or "192.168.31.10",
        "ipv6": raw.get("block_page_ipv6") or detect_host_lan_ipv6(),
    }


@router.api_route("/blocked", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def render_blocked_page(request: Request):
    db = await get_db()
    cfg = await _read_block_page_config(db)

    candidate = (
        request.query_params.get("host")
        or request.query_params.get("domain")
        or ""
    ).strip()
    if not candidate:
        hdr_host = request.headers.get("host", "")
        if not _is_local_host_header(hdr_host):
            candidate = hdr_host.split(":", 1)[0].strip()

    reason = ""
    client_ip = request.client.host if request.client else ""
    if candidate:
        async with db.execute(
            """
            SELECT reason FROM blocked_websites
            WHERE domain = ? AND (scope = 'global' OR device_ip = ?)
            ORDER BY CASE WHEN scope = 'device' THEN 0 ELSE 1 END LIMIT 1
            """,
            (candidate.lower().rstrip("."), client_ip),
        ) as cur:
            row = await cur.fetchone()
            if row and row["reason"]:
                reason = str(row["reason"])
    elif client_ip:
        async with db.execute(
            """
            SELECT domain, reason FROM activity_log
            WHERE client_ip = ? AND status = 'blocked'
            ORDER BY ts DESC LIMIT 1
            """,
            (client_ip,),
        ) as cur:
            row = await cur.fetchone()
            if row:
                candidate = str(row["domain"] or "")
                reason = str(row["reason"] or "")

    accent_hex, accent_bg, accent_border = ACCENT_STYLES[cfg["accent"]]
    title_html = html.escape(cfg["title"])
    message_html = html.escape(cfg["message"])
    footer_html = html.escape(cfg["footer"])
    domain_block = ""
    if cfg["show_domain"] and candidate:
        safe_dom = html.escape(candidate[:180])
        reason_html = f'<div class="reason">{html.escape(reason[:140])}</div>' if reason else ""
        domain_block = f'<div class="domain-box"><span class="domain-label">Blocked domain</span><span class="domain-val">{safe_dom}</span>{reason_html}</div>'

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title_html} — Kinetix</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      min-height: 100vh;
      background: #141415;
      color: #ededed;
      font-family: "Geist", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
      -webkit-font-smoothing: antialiased;
    }}
    .card {{
      width: 100%;
      max-width: 460px;
      background: #19191b;
      border: 1px solid rgba(237,237,237,0.09);
      border-radius: 16px;
      padding: 36px 32px;
      text-align: center;
    }}
    .brand {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      margin-bottom: 24px;
      color: #a1a1a6;
      font-size: 13px;
      font-weight: 500;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      font-weight: 500;
      color: {accent_hex};
      background: {accent_bg};
      border: 1px solid {accent_border};
      padding: 5px 12px;
      border-radius: 999px;
      margin-bottom: 16px;
    }}
    .dot {{
      width: 6px;
      height: 6px;
      border-radius: 999px;
      background: {accent_hex};
    }}
    h1 {{
      font-size: 21px;
      font-weight: 600;
      letter-spacing: -0.02em;
      line-height: 1.3;
      margin-bottom: 10px;
    }}
    .msg {{
      font-size: 14px;
      line-height: 1.6;
      color: #a1a1a6;
    }}
    .domain-box {{
      margin-top: 22px;
      background: #141415;
      border: 1px solid rgba(237,237,237,0.08);
      border-radius: 10px;
      padding: 12px 14px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .domain-label {{
      font-size: 11px;
      color: #85858b;
    }}
    .domain-val {{
      font-size: 14px;
      font-weight: 500;
      color: #ededed;
      word-break: break-all;
    }}
    .reason {{
      margin-top: 4px;
      font-size: 12px;
      color: {accent_hex};
    }}
    .footer {{
      margin-top: 24px;
      padding-top: 18px;
      border-top: 1px solid rgba(237,237,237,0.07);
      font-size: 12px;
      color: #85858b;
      line-height: 1.5;
    }}
  </style>
</head>
<body>
  <main class="card">
    <div class="brand">
      <svg width="24" height="24" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
        <rect x="1.5" y="1.5" width="61" height="61" rx="14.5" fill="#18181b" stroke="rgba(237,237,237,0.14)" stroke-width="1.5"/>
        <rect x="16.5" y="15.5" width="6.5" height="33" rx="3.25" fill="#ededed"/>
        <path d="M 45 17 L 28.5 31.5" stroke="#4cc38a" stroke-width="6" stroke-linecap="round"/>
        <path d="M 34.5 36 L 45 47.5" stroke="#52a8ff" stroke-width="6" stroke-linecap="round"/>
      </svg>
      <span>Kinetix Network Policy</span>
    </div>
    <div>
      <span class="badge"><span class="dot"></span>Blocked</span>
    </div>
    <h1>{title_html}</h1>
    <p class="msg">{message_html}</p>
    {domain_block}
    <p class="footer">{footer_html}</p>
  </main>
</body>
</html>"""
    return HTMLResponse(content=page, status_code=200)


@router.get("/api/blocking/overview")
async def blocking_overview(_: dict = Depends(get_current_user)):
    db = await get_db()
    global_policy = await get_adguard_global_blocking()
    catalog = await get_adguard_services_catalog()
    valid_ids = {s["id"] for s in catalog}

    categories = []
    for cat in BLOCK_CATEGORIES:
        svcs = [sid for sid in cat["services"] if not valid_ids or sid in valid_ids]
        if svcs:
            categories.append({
                "id": cat["id"],
                "name": cat["name"],
                "description": cat["description"],
                "services": svcs,
            })

    async with db.execute("SELECT * FROM blocked_websites ORDER BY created_at DESC, id DESC") as cur:
        websites = [dict(r) for r in await cur.fetchall()]

    block_page = await _read_block_page_config(db)
    homelab_exemption = await get_homelab_exemption_status()
    diagnostics = await get_blocking_diagnostics()
    return {
        "global": global_policy,
        "categories": categories,
        "all_services": catalog,
        "blocked_websites": websites,
        "block_page": block_page,
        "homelab_exemption": homelab_exemption,
        "diagnostics": diagnostics,
    }


@router.post("/api/blocking/homelab-exemption/enforce")
async def enforce_homelab_exemption(body: HomelabExemptionBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    res = await ensure_homelab_exemption(custom_ips=body.custom_ips)
    if not res.get("ok"):
        status_code = 400 if res.get("validation_error") else 502
        raise HTTPException(status_code=status_code, detail=res.get("message") or "Failed to update Homelab exemption")
    status = res["status"]
    await alert_manager.emit_event(
        db,
        severity="info",
        source="blocking:homelab",
        title="Homelab & Docker DNS exemption verified",
        detail=f"Client '{status.get('client_name')}' exempt with {len(status.get('current_ids') or [])} protected IP/CIDR entries.",
    )
    return {"ok": True, "homelab_exemption": status}


@router.put("/api/blocking/global")
async def update_global_blocking(body: GlobalBlockingBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    if await get_setting(db, "homelab_exempt_enabled", "1") != "0":
        await ensure_homelab_exemption()
    changes: list[str] = []

    if body.parental_enabled is not None:
        res = await set_adguard_global_parental(body.parental_enabled)
        if not res.get("ok"):
            raise HTTPException(status_code=502, detail=res.get("message") or "Parental update failed")
        changes.append(f"Adult filter {'enabled' if body.parental_enabled else 'disabled'}")

    if body.nsfw_list_enabled is not None:
        res = await set_adguard_nsfw_blocklist(body.nsfw_list_enabled)
        if not res.get("ok"):
            raise HTTPException(status_code=502, detail=res.get("message") or "NSFW blocklist update failed")
        changes.append(f"NSFW blocklist {'enabled' if body.nsfw_list_enabled else 'disabled'}")

    if body.safe_search_enabled is not None:
        res = await set_adguard_global_safesearch(body.safe_search_enabled)
        if not res.get("ok"):
            raise HTTPException(status_code=502, detail=res.get("message") or "Safe Search update failed")
        changes.append(f"Safe Search {'enabled' if body.safe_search_enabled else 'disabled'}")

    if body.blocked_services is not None:
        res = await set_adguard_global_blocked_services(body.blocked_services)
        if not res.get("ok"):
            raise HTTPException(status_code=502, detail=res.get("message") or "Blocked services update failed")
        changes.append(f"{len(res['blocked_services'])} global services blocked")

    if changes:
        await clear_adguard_dns_cache()
        await alert_manager.emit_event(
            db,
            severity="info",
            source="blocking:global",
            title="Updated network content policy",
            detail="; ".join(changes),
        )

    return {
        "ok": True,
        "global": await get_adguard_global_blocking(),
        "homelab_exemption": await get_homelab_exemption_status(),
    }


@router.get("/api/blocking/device/{device_id}")
async def get_device_blocking(device_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT id, ip, custom_name, hostname FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = str(row["ip"] or "").strip()
    extra_csv = await get_setting(db, "homelab_exempt_ips", "")
    protected = is_protected_homelab_ip(ip, extra_csv)
    policy = await get_adguard_client_policy(ip)
    async with db.execute(
        "SELECT * FROM blocked_websites WHERE scope = 'device' AND device_ip = ? ORDER BY created_at DESC",
        (ip,),
    ) as cur:
        websites = [dict(r) for r in await cur.fetchall()]
    return {"device_id": device_id, "ip": ip, "protected": protected, "policy": policy, "blocked_websites": websites}


@router.put("/api/blocking/device/{device_id}")
async def update_device_blocking(device_id: int, body: DeviceBlockingBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT id, ip, mac, custom_name, hostname FROM devices WHERE id = ?", (device_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Device not found")
    ip = str(row["ip"] or "").strip()
    mac = str(row["mac"] or "").strip()
    extra_csv = await get_setting(db, "homelab_exempt_ips", "")
    if is_protected_homelab_ip(ip, extra_csv):
        raise HTTPException(
            status_code=400,
            detail="This IP belongs to the homelab server, Docker network, or gateway and is protected from content blocking.",
        )
    label = str(row["custom_name"] or row["hostname"] or ip)
    res = await set_adguard_client_policy(
        ip,
        label,
        parental_enabled=body.parental_enabled,
        safe_search_enabled=body.safe_search_enabled,
        blocked_services=body.blocked_services,
        mac=mac,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("message") or "Device policy update failed")
    await clear_adguard_dns_cache()
    await alert_manager.emit_event(
        db,
        severity="info",
        source=f"blocking:device:{ip}",
        title=f"Updated blocking policy for {label}",
        detail=f"Adult={'on' if res['parental_enabled'] else 'off'}, SafeSearch={'on' if res['safe_search_enabled'] else 'off'}, {len(res['blocked_services'])} service(s) blocked.",
    )
    return {"ok": True, "policy": await get_adguard_client_policy(ip)}


@router.post("/api/blocking/websites")
async def add_blocked_website(body: BlockedWebsiteCreateBody, _: dict = Depends(get_current_user)):
    domain = normalize_block_domain(body.domain)
    if not domain:
        raise HTTPException(status_code=400, detail="Enter a valid domain (for example, example.com)")
    if body.scope not in ("global", "device"):
        raise HTTPException(status_code=400, detail="Scope must be global or device")

    db = await get_db()
    device_ip = ""
    device_name = ""
    device_ips: list[str] = []
    if body.scope == "global":
        if await get_setting(db, "homelab_exempt_enabled", "1") != "0":
            await ensure_homelab_exemption()
    elif body.scope == "device":
        if not body.device_id:
            raise HTTPException(status_code=400, detail="Select a device for per-device blocking")
        async with db.execute("SELECT ip, mac, custom_name, hostname FROM devices WHERE id = ?", (body.device_id,)) as cur:
            row = await cur.fetchone()
        if not row or not row["ip"]:
            raise HTTPException(status_code=404, detail="Device not found")
        device_ip = str(row["ip"]).strip()
        extra_csv = await get_setting(db, "homelab_exempt_ips", "")
        if is_protected_homelab_ip(device_ip, extra_csv):
            raise HTTPException(
                status_code=400,
                detail="Cannot block websites on the homelab server, Docker network, or gateway.",
            )
        device_name = str(row["custom_name"] or row["hostname"] or device_ip)
        ipv6s = await get_device_ipv6_addrs(str(row["mac"] or ""))
        device_ips = [device_ip, *ipv6s]

    res = await apply_adguard_scoped_domain_rule(
        domain,
        body.scope,
        device_ip=device_ip,
        block=True,
        device_ips=device_ips,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("message") or "Failed to apply AdGuard rule")
    await clear_adguard_dns_cache()

    now = int(time.time())
    reason = body.reason.strip()[:120]
    await db.execute(
        """
        INSERT INTO blocked_websites (domain, scope, device_ip, device_name, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(domain, scope, device_ip) DO UPDATE SET
            device_name = excluded.device_name,
            reason = excluded.reason,
            created_at = excluded.created_at
        """,
        (domain, body.scope, device_ip, device_name, reason, now),
    )
    await db.commit()

    async with db.execute(
        "SELECT * FROM blocked_websites WHERE domain = ? AND scope = ? AND device_ip = ?",
        (domain, body.scope, device_ip),
    ) as cur:
        saved = dict(await cur.fetchone())

    scope_label = "entire network" if body.scope == "global" else device_name
    await alert_manager.emit_event(
        db,
        severity="info",
        source="blocking:website",
        title=f"Blocked {domain} ({scope_label})",
        detail=reason or res.get("rule", ""),
    )
    return {"ok": True, "website": saved}


@router.delete("/api/blocking/websites/{rule_id}")
async def remove_blocked_website(rule_id: int, _: dict = Depends(get_current_user)):
    db = await get_db()
    async with db.execute("SELECT * FROM blocked_websites WHERE id = ?", (rule_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Blocked website entry not found")

    device_ips: list[str] = []
    if row["scope"] == "device" and row["device_ip"]:
        dev_ip = str(row["device_ip"]).strip()
        device_ips = [dev_ip]
        async with db.execute("SELECT mac FROM devices WHERE ip = ? LIMIT 1", (dev_ip,)) as cur:
            drow = await cur.fetchone()
        if drow and drow["mac"]:
            device_ips.extend(await get_device_ipv6_addrs(str(drow["mac"])))

    res = await apply_adguard_scoped_domain_rule(
        row["domain"],
        row["scope"],
        device_ip=row["device_ip"],
        block=False,
        device_ips=device_ips,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=502, detail=res.get("message") or "Failed to remove AdGuard rule")

    await clear_adguard_dns_cache()
    await db.execute("DELETE FROM blocked_websites WHERE id = ?", (rule_id,))
    await db.commit()
    return {"ok": True}


@router.put("/api/blocking/page")
async def update_block_page(body: BlockPageUpdateBody, _: dict = Depends(get_current_user)):
    db = await get_db()
    if body.title is not None:
        await set_setting(db, "block_page_title", body.title.strip()[:120] or "Access to this website is blocked")
    if body.message is not None:
        await set_setting(db, "block_page_message", body.message.strip()[:300])
    if body.footer is not None:
        await set_setting(db, "block_page_footer", body.footer.strip()[:200])
    if body.accent is not None and body.accent in ACCENT_STYLES:
        await set_setting(db, "block_page_accent", body.accent)
    if body.show_domain is not None:
        await set_setting(db, "block_page_show_domain", "1" if body.show_domain else "0")
    if body.ip is not None:
        await set_setting(db, "block_page_ip", body.ip.strip())
    if body.ipv6 is not None:
        await set_setting(db, "block_page_ipv6", body.ipv6.strip())

    mode_res = None
    if body.mode in ("default", "custom_ip"):
        cur_cfg = await _read_block_page_config(db)
        ip_val = (body.ip if body.ip is not None else cur_cfg["ip"]).strip()
        ipv6_val = (body.ipv6 if body.ipv6 is not None else cur_cfg["ipv6"]).strip()
        mode_res = await set_adguard_blocking_mode(body.mode, ipv4=ip_val, ipv6=ipv6_val)
        if not mode_res.get("ok"):
            raise HTTPException(status_code=502, detail=mode_res.get("message") or "AdGuard blocking mode update failed")
        await clear_adguard_dns_cache()

    return {
        "ok": True,
        "block_page": await _read_block_page_config(db),
        "global": await get_adguard_global_blocking(),
    }
