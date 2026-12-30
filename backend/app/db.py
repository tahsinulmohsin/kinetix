from __future__ import annotations

import os
import time
from typing import Any, Optional

import aiosqlite

from .auth import hash_password
from .config import settings

_db_conn: Optional[aiosqlite.Connection] = None

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip TEXT NOT NULL UNIQUE,
    mac TEXT DEFAULT '',
    hostname TEXT DEFAULT '',
    vendor TEXT DEFAULT '',
    custom_name TEXT DEFAULT '',
    icon TEXT DEFAULT 'device',
    tag TEXT DEFAULT 'Unknown',
    static_ip_label TEXT DEFAULT '',
    is_known INTEGER NOT NULL DEFAULT 0,
    is_online INTEGER NOT NULL DEFAULT 1,
    missed_scans INTEGER NOT NULL DEFAULT 0,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_devices_ip ON devices(ip);
CREATE INDEX IF NOT EXISTS idx_devices_mac ON devices(mac);

CREATE TABLE IF NOT EXISTS service_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT NOT NULL UNIQUE,
    service_name TEXT NOT NULL,
    category TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    client_ip TEXT NOT NULL,
    device_id INTEGER,
    domain TEXT NOT NULL,
    service_name TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT DEFAULT '',
    query_type TEXT DEFAULT 'A',
    hits INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY(device_id) REFERENCES devices(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_log(ts DESC);
CREATE INDEX IF NOT EXISTS idx_activity_client ON activity_log(client_ip, ts DESC);
CREATE INDEX IF NOT EXISTS idx_activity_status ON activity_log(status);

CREATE TABLE IF NOT EXISTS dns_stats_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    num_dns_queries INTEGER NOT NULL DEFAULT 0,
    num_blocked_filtering INTEGER NOT NULL DEFAULT 0,
    avg_processing_time REAL NOT NULL DEFAULT 0.0
);

CREATE INDEX IF NOT EXISTS idx_dns_stats_ts ON dns_stats_snapshots(ts DESC);

CREATE TABLE IF NOT EXISTS ping_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target TEXT NOT NULL UNIQUE,
    probe_type TEXT NOT NULL DEFAULT 'icmp',
    role TEXT NOT NULL DEFAULT 'service',
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS telemetry_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    latency_ms REAL,
    jitter_ms REAL,
    packet_loss_pct REAL NOT NULL DEFAULT 0.0,
    is_up INTEGER NOT NULL DEFAULT 1,
    error TEXT DEFAULT '',
    FOREIGN KEY(target_id) REFERENCES ping_targets(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_telemetry_target_ts ON telemetry_samples(target_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry_samples(ts DESC);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    severity TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT DEFAULT '',
    suppressed_by TEXT DEFAULT '',
    acknowledged INTEGER NOT NULL DEFAULT 0,
    dismissed INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_unread ON events(acknowledged, dismissed);

CREATE TABLE IF NOT EXISTS bandwidth_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    down_bps INTEGER NOT NULL,
    up_bps INTEGER NOT NULL,
    down_delta_bytes INTEGER NOT NULL DEFAULT 0,
    up_delta_bytes INTEGER NOT NULL DEFAULT 0,
    total_down_bytes INTEGER NOT NULL DEFAULT 0,
    total_up_bytes INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'host_interface'
);

CREATE INDEX IF NOT EXISTS idx_bw_samples_ts ON bandwidth_samples(ts DESC);

CREATE TABLE IF NOT EXISTS bandwidth_hourly (
    hour_ts INTEGER PRIMARY KEY,
    down_bytes INTEGER NOT NULL DEFAULT 0,
    up_bytes INTEGER NOT NULL DEFAULT 0,
    peak_down_bps INTEGER NOT NULL DEFAULT 0,
    peak_up_bps INTEGER NOT NULL DEFAULT 0,
    samples INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS device_bandwidth_hourly (
    hour_ts INTEGER NOT NULL,
    mac TEXT NOT NULL,
    ip TEXT DEFAULT '',
    name TEXT DEFAULT '',
    down_bytes INTEGER NOT NULL DEFAULT 0,
    up_bytes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (hour_ts, mac)
);

CREATE INDEX IF NOT EXISTS idx_dev_bw_hour ON device_bandwidth_hourly(hour_ts DESC);

CREATE TABLE IF NOT EXISTS isp_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    isp_name TEXT NOT NULL,
    asn TEXT DEFAULT '',
    public_ip TEXT NOT NULL,
    wan_ip TEXT DEFAULT '',
    wan_type TEXT DEFAULT '',
    city TEXT DEFAULT '',
    country TEXT DEFAULT '',
    started_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    ended_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_isp_sessions_started ON isp_sessions(started_at DESC);

CREATE TABLE IF NOT EXISTS speedtest_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    remote_id INTEGER UNIQUE,
    ts INTEGER NOT NULL,
    download_mbps REAL NOT NULL,
    upload_mbps REAL NOT NULL,
    ping_ms REAL NOT NULL,
    server_name TEXT DEFAULT '',
    server_host TEXT DEFAULT '',
    result_url TEXT DEFAULT '',
    failed INTEGER NOT NULL DEFAULT 0,
    scheduled INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_speedtest_ts ON speedtest_results(ts DESC);

CREATE TABLE IF NOT EXISTS blocked_websites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'global',
    device_ip TEXT NOT NULL DEFAULT '',
    device_name TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    UNIQUE(domain, scope, device_ip)
);

CREATE INDEX IF NOT EXISTS idx_blocked_websites_scope ON blocked_websites(scope, device_ip);
"""

SEED_RULES = [
    ("youtube.com", "YouTube", "Streaming"),
    ("googlevideo.com", "YouTube", "Streaming"),
    ("ytimg.com", "YouTube", "Streaming"),
    ("youtu.be", "YouTube", "Streaming"),
    ("youtubei.googleapis.com", "YouTube", "Streaming"),
    ("ggpht.com", "YouTube", "Streaming"),
    ("netflix.com", "Netflix", "Streaming"),
    ("nflxvideo.net", "Netflix", "Streaming"),
    ("nflximg.net", "Netflix", "Streaming"),
    ("nflxso.net", "Netflix", "Streaming"),
    ("nflxext.com", "Netflix", "Streaming"),
    ("primevideo.com", "Prime Video", "Streaming"),
    ("aiv-cdn.net", "Prime Video", "Streaming"),
    ("aiv-delivery.net", "Prime Video", "Streaming"),
    ("pv-cdn.net", "Prime Video", "Streaming"),
    ("disneyplus.com", "Disney+", "Streaming"),
    ("hotstar.com", "Hotstar", "Streaming"),
    ("bamgrid.com", "Disney+", "Streaming"),
    ("dssott.com", "Disney+", "Streaming"),
    ("tv.apple.com", "Apple TV", "Streaming"),
    ("twitch.tv", "Twitch", "Streaming"),
    ("ttvnw.net", "Twitch", "Streaming"),
    ("spotify.com", "Spotify", "Streaming"),
    ("scdn.co", "Spotify", "Streaming"),
    ("spotifycdn.com", "Spotify", "Streaming"),
    ("instagram.com", "Meta / Instagram", "Social"),
    ("cdninstagram.com", "Meta / Instagram", "Social"),
    ("fbcdn.net", "Meta / Instagram", "Social"),
    ("facebook.com", "Meta / Facebook", "Social"),
    ("facebook.net", "Meta / Facebook", "Social"),
    ("fbsbx.com", "Meta / Facebook", "Social"),
    ("messenger.com", "Messenger", "Messaging"),
    ("whatsapp.net", "WhatsApp", "Messaging"),
    ("whatsapp.com", "WhatsApp", "Messaging"),
    ("telegram.org", "Telegram", "Messaging"),
    ("t.me", "Telegram", "Messaging"),
    ("tiktok.com", "TikTok", "Social"),
    ("tiktokcdn.com", "TikTok", "Social"),
    ("tiktokv.com", "TikTok", "Social"),
    ("musical.ly", "TikTok", "Social"),
    ("x.com", "X / Twitter", "Social"),
    ("twitter.com", "X / Twitter", "Social"),
    ("twimg.com", "X / Twitter", "Social"),
    ("linkedin.com", "LinkedIn", "Social"),
    ("licdn.com", "LinkedIn", "Social"),
    ("byteoversea.com", "TikTok Telemetry", "Telemetry"),
    ("reddit.com", "Reddit", "Social"),
    ("redd.it", "Reddit", "Social"),
    ("discord.com", "Discord", "Messaging"),
    ("discordapp.com", "Discord", "Messaging"),
    ("discord.gg", "Discord", "Messaging"),
    ("zoom.us", "Zoom", "Productivity"),
    ("meet.google.com", "Google Meet", "Productivity"),
    ("grammarly.com", "Grammarly", "Productivity"),
    ("grammarly.io", "Grammarly", "Productivity"),
    ("wordpress.com", "WordPress", "Productivity"),
    ("wp.com", "WordPress", "Productivity"),
    ("evolution-api.com", "Evolution API", "Homelab"),
    ("speedtest.net", "Speedtest", "Utilities"),
    ("ooklaserver.net", "Speedtest", "Utilities"),
    ("prothomalo.com", "Prothom Alo", "News"),
    ("*.vivo.com.cn", "Vivo Telemetry", "Telemetry"),
    ("*.vivoglobal.com", "Vivo Telemetry", "Telemetry"),
    ("*.xiaomi.com", "Xiaomi Telemetry", "Telemetry"),
    ("*.miui.com", "Xiaomi Telemetry", "Telemetry"),
    ("doubleclick.net", "Google Ads", "Ads / Trackers"),
    ("googlesyndication.com", "Google Ads", "Ads / Trackers"),
    ("google-analytics.com", "Google Analytics", "Telemetry"),
    ("github.com", "GitHub", "Development"),
    ("githubusercontent.com", "GitHub", "Development"),
    ("openai.com", "OpenAI", "AI"),
    ("chatgpt.com", "OpenAI", "AI"),
    ("anthropic.com", "Anthropic", "AI"),
    ("claude.ai", "Anthropic", "AI"),
    ("cloudflare.com", "Cloudflare", "Infrastructure"),
    ("cloudflare-dns.com", "Cloudflare", "Infrastructure"),
    ("amazonaws.com", "Amazon / AWS", "Cloud"),
    ("apple.com", "Apple", "Ecosystem"),
    ("icloud.com", "Apple iCloud", "Cloud"),
    ("microsoft.com", "Microsoft", "Ecosystem"),
    ("windowsupdate.com", "Windows Update", "System"),
    ("steampowered.com", "Steam", "Gaming"),
    ("steamcommunity.com", "Steam", "Gaming"),
    ("playstation.net", "PlayStation", "Gaming"),
    ("xboxlive.com", "Xbox Live", "Gaming"),
    ("nintendo.net", "Nintendo", "Gaming"),
    ("epicgames.com", "Epic Games", "Gaming"),
    ("roblox.com", "Roblox", "Gaming"),
    ("*.local", "Homelab", "Homelab"),
    ("*.lan", "Homelab", "Homelab"),
    ("*.home.arpa", "Homelab", "Homelab"),
    ("tahsin-server", "Homelab", "Homelab"),
    ("mail.google.com", "Gmail", "Productivity"),
    ("gemini.google.com", "Gemini", "AI"),
    ("drive.google.com", "Google Drive", "Productivity"),
    ("docs.google.com", "Google Docs", "Productivity"),
    ("calendar.google.com", "Google Calendar", "Productivity"),
    ("maps.google.com", "Google Maps", "Utilities"),
    ("photos.google.com", "Google Photos", "Ecosystem"),
    ("*.xx.fbcdn.net", "Meta / Facebook", "Social"),
    ("google.com", "Google", "Web"),
    ("gstatic.com", "Google Static CDN", "Infrastructure"),
    ("safebrowsing.google.com", "Chrome Safe Browsing", "System"),
    ("clients1.google.com", "Google Background", "System"),
    ("clients2.google.com", "Google Background", "System"),
    ("clients3.google.com", "Google Background", "System"),
    ("clients4.google.com", "Google Background", "System"),
    ("clients6.google.com", "Google Background", "System"),
    ("googleapis.com", "Google APIs", "Infrastructure"),
    ("googletagmanager.com", "Google Tag Manager", "Telemetry"),
    ("googletagservices.com", "Google Tag Manager", "Telemetry"),
    ("jsdelivr.net", "jsDelivr CDN", "Infrastructure"),
    ("gravatar.com", "Gravatar", "Infrastructure"),
    ("w.org", "WordPress CDN", "Infrastructure"),
    ("nel.cloudflare.com", "Cloudflare Telemetry", "Telemetry"),
    ("cloudflareinsights.com", "Cloudflare Telemetry", "Telemetry"),
    ("adblockplus.org", "Adblock Filter Update", "System"),
    ("zoominfo.com", "ZoomInfo Tracker", "Telemetry"),
    ("zi-scripts.com", "ZoomInfo Tracker", "Telemetry"),
    ("bruteprotect.com", "Jetpack Security", "Infrastructure"),
    ("public-api.wordpress.com", "WordPress API", "Infrastructure"),
]


async def get_db() -> aiosqlite.Connection:
    if _db_conn is None:
        raise RuntimeError("Database not initialized")
    return _db_conn


async def init_db() -> aiosqlite.Connection:
    global _db_conn
    os.makedirs(os.path.dirname(settings.db_path) or ".", exist_ok=True)
    conn = await aiosqlite.connect(settings.db_path)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA journal_mode=WAL;")
    await conn.execute("PRAGMA synchronous=NORMAL;")
    await conn.execute("PRAGMA busy_timeout=5000;")
    await conn.execute("PRAGMA foreign_keys=ON;")
    await conn.executescript(SCHEMA_SQL)
    # Backfill bandwidth_hourly once from existing bandwidth_samples if empty
    async with conn.execute("SELECT COUNT(*) AS c FROM bandwidth_hourly") as cur:
        bh_count = (await cur.fetchone())["c"]
    if bh_count == 0:
        await conn.execute(
            """
            INSERT OR IGNORE INTO bandwidth_hourly (hour_ts, down_bytes, up_bytes, peak_down_bps, peak_up_bps, samples)
            SELECT (ts / 3600) * 3600 AS hour_ts,
                   COALESCE(SUM(down_delta_bytes), 0),
                   COALESCE(SUM(up_delta_bytes), 0),
                   COALESCE(MAX(down_bps), 0),
                   COALESCE(MAX(up_bps), 0),
                   COUNT(*)
            FROM bandwidth_samples
            GROUP BY hour_ts
            """
        )

    await conn.commit()

    now = int(time.time())

    # Seed admin user if no users exist
    async with conn.execute("SELECT COUNT(*) AS c FROM users") as cur:
        count = (await cur.fetchone())["c"]
    if count == 0:
        await conn.execute(
            "INSERT INTO users (username, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (settings.admin_user, hash_password(settings.admin_password), now, now),
        )

    # Seed settings defaults (do not overwrite existing user edits)
    default_settings = {
        "adguard_url": settings.adguard_url,
        "adguard_user": settings.adguard_user,
        "adguard_pass": settings.adguard_pass,
        "alert_failure_threshold": str(settings.alert_failure_threshold),
        "discovery_interval_sec": str(settings.discovery_interval_sec),
        "ping_interval_sec": str(settings.ping_interval_sec),
        "metrics_retention_days": str(settings.metrics_retention_days),
        "lan_subnet": settings.lan_subnet,
        "gateway_ip": settings.gateway_ip,
        "router_provider": settings.router_provider,
        "router_url": settings.router_url or f"http://{settings.gateway_ip}",
        "router_username": settings.router_username,
        "router_password": settings.router_password,
        "router_wan_iface": settings.router_wan_iface,
        "router_snmp_community": settings.router_snmp_community,
        "wan_capacity_mbps": str(settings.wan_capacity_mbps),
        "speedtest_url": "http://127.0.0.1:5454",
        "speedtest_token": "",
        "daily_device_quota_gb": "15",
        "sustained_speed_mbps": "80",
        "sustained_speed_minutes": "3",
        "block_page_title": "Access to this website is blocked",
        "block_page_message": "This domain is restricted by your network content policy.",
        "block_page_footer": "Contact your network administrator if you believe this is a mistake.",
        "block_page_accent": "red",
        "block_page_show_domain": "1",
        "block_page_ip": "192.168.31.10",
        "block_page_ipv6": "",
        "homelab_exempt_enabled": "1",
        "homelab_exempt_ips": "",
    }
    for key, val in default_settings.items():
        await conn.execute(
            "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
            (key, val, now),
        )

    # Seed ping targets
    async with conn.execute("SELECT COUNT(*) AS c FROM ping_targets") as cur:
        t_count = (await cur.fetchone())["c"]
    if t_count == 0:
        targets = [
            ("Local Gateway", settings.gateway_ip, "icmp", "gateway", 1),
            ("Cloudflare DNS", "1.1.1.1", "icmp", "isp", 1),
            ("Google DNS", "8.8.8.8", "icmp", "isp", 1),
            ("AdGuard Home", f"{settings.adguard_url.rstrip('/')}/", "http", "service", 1),
        ]
        await conn.executemany(
            "INSERT OR IGNORE INTO ping_targets (name, target, probe_type, role, enabled) VALUES (?, ?, ?, ?, ?)",
            targets,
        )

    # Always insert newly added default service rules without overwriting user rules
    await conn.executemany(
        "INSERT OR IGNORE INTO service_rules (pattern, service_name, category, enabled) VALUES (?, ?, ?, 1)",
        SEED_RULES,
    )

    # Reclassify noisy Google/Chrome/CDN background rules & existing activity rows idempotently
    await conn.execute(
        "UPDATE service_rules SET service_name = 'Google Static CDN', category = 'Infrastructure' WHERE pattern = 'gstatic.com'"
    )
    reclassify_sql = [
        ("UPDATE activity_log SET service_name = 'Chrome Safe Browsing', category = 'System' WHERE domain LIKE '%safebrowsing.google.com'"),
        ("UPDATE activity_log SET service_name = 'Google Background', category = 'System' WHERE domain LIKE 'clients%.google.com'"),
        ("UPDATE activity_log SET service_name = 'Google Static CDN', category = 'Infrastructure' WHERE domain LIKE '%gstatic.com'"),
        ("UPDATE activity_log SET service_name = 'Google APIs', category = 'Infrastructure' WHERE domain LIKE '%googleapis.com' AND domain NOT LIKE '%youtubei.googleapis.com'"),
        ("UPDATE activity_log SET service_name = 'Google Tag Manager', category = 'Telemetry' WHERE domain LIKE '%googletagmanager.com' OR domain LIKE '%googletagservices.com'"),
        ("UPDATE activity_log SET service_name = 'jsDelivr CDN', category = 'Infrastructure' WHERE domain LIKE '%jsdelivr.net'"),
        ("UPDATE activity_log SET service_name = 'Gravatar', category = 'Infrastructure' WHERE domain LIKE '%gravatar.com'"),
        ("UPDATE activity_log SET service_name = 'WordPress CDN', category = 'Infrastructure' WHERE domain = 's.w.org' OR domain LIKE '%.w.org'"),
        ("UPDATE activity_log SET service_name = 'Cloudflare Telemetry', category = 'Telemetry' WHERE domain LIKE '%nel.cloudflare.com' OR domain LIKE '%cloudflareinsights.com'"),
        ("UPDATE activity_log SET service_name = 'Adblock Filter Update', category = 'System' WHERE domain LIKE '%adblockplus.org'"),
        ("UPDATE activity_log SET service_name = 'ZoomInfo Tracker', category = 'Telemetry' WHERE domain LIKE '%zoominfo.com' OR domain LIKE '%zi-scripts.com'"),
        ("UPDATE activity_log SET service_name = 'Jetpack Security', category = 'Infrastructure' WHERE domain LIKE '%bruteprotect.com'"),
        ("UPDATE activity_log SET service_name = 'WordPress API', category = 'Infrastructure' WHERE domain LIKE '%public-api.wordpress.com'"),
    ]
    for stmt in reclassify_sql:
        await conn.execute(stmt)

    await conn.execute(
        """
        UPDATE activity_log
        SET status = CASE
            WHEN reason LIKE 'Filtered%' THEN 'blocked'
            ELSE 'allowed'
        END
        WHERE (reason LIKE 'NotFiltered%' AND status = 'blocked')
           OR (reason LIKE 'Rewrite%' AND status = 'blocked')
           OR (reason = '' AND status = 'blocked')
        """
    )
    # Backfill bandwidth_hourly once from existing bandwidth_samples if empty
    async with conn.execute("SELECT COUNT(*) AS c FROM bandwidth_hourly") as cur:
        bh_count = (await cur.fetchone())["c"]
    if bh_count == 0:
        await conn.execute(
            """
            INSERT OR IGNORE INTO bandwidth_hourly (hour_ts, down_bytes, up_bytes, peak_down_bps, peak_up_bps, samples)
            SELECT (ts / 3600) * 3600 AS hour_ts,
                   COALESCE(SUM(down_delta_bytes), 0),
                   COALESCE(SUM(up_delta_bytes), 0),
                   COALESCE(MAX(down_bps), 0),
                   COALESCE(MAX(up_bps), 0),
                   COUNT(*)
            FROM bandwidth_samples
            GROUP BY hour_ts
            """
        )

    await conn.commit()
    _db_conn = conn
    return conn


async def close_db() -> None:
    global _db_conn
    if _db_conn is not None:
        await _db_conn.close()
        _db_conn = None


async def get_setting(db: aiosqlite.Connection, key: str, default: str = "") -> str:
    async with db.execute("SELECT value FROM settings WHERE key = ?", (key,)) as cur:
        row = await cur.fetchone()
    return row["value"] if row else default


async def set_setting(db: aiosqlite.Connection, key: str, value: str) -> None:
    now = int(time.time())
    await db.execute(
        """
        INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, now),
    )
    await db.commit()


async def get_all_settings(db: aiosqlite.Connection) -> dict[str, Any]:
    async with db.execute("SELECT key, value FROM settings") as cur:
        rows = await cur.fetchall()
    return {r["key"]: r["value"] for r in rows}
