# Changelog

## v1.0.0 — 2026-12-30

Initial public release of Kinetix, a self-hosted homelab network monitor built with FastAPI, SQLite (WAL), React, Vite, and Tailwind CSS inside a single Docker container (~55 MiB RAM).

### Features
- **Live speed and bandwidth analytics:** Polls Xiaomi MiWiFi routers (`misystem/status`) for whole-network and per-device download/upload speeds with WebSocket updates every 2 seconds. Stores 90-day hourly rollups for session, 1h, 3h, 6h, 12h, 1d, 1w, 1m, and custom date-range views with CSV export.
- **ISP and WAN session monitor:** Tracks ISP name, ASN, public IP, WAN IP, CGNAT status, and PPPoE session uptime without storing or exposing PPPoE credentials.
- **Speedtest Tracker integration:** Syncs results from a local Speedtest Tracker instance and compares delivered download/upload speeds against the configured package speed on Overview and Bandwidth usage.
- **AdGuard Home live activity:** Polls `/control/querylog` and `/control/stats`, maps domains to readable service badges, groups recent activity by device with exact hostnames, and provides one-click Allow / Block domain actions (`$client=` rules remain untouched).
- **Device inventory and router controls:** Periodic ARP/ping discovery, OUI vendor lookup, Xiaomi router device name sync, Wi-Fi band and signal reporting (Ethernet, 2.4 GHz, 5 GHz), weak-signal flags, one-click internet pause/resume (`xqsystem/set_mac_filter`), per-device AdGuard service blocking, DNS bypass detection, Wake-on-LAN, 5-packet ping, reverse DNS, and a 24-hour device activity strip.
- **Host vitals and container monitoring:** Reads `/proc` and `/sys` directly for CPU usage, temperature, RAM, disk space, and AC/battery status with thermal, disk, and power alerts. Read-only Docker socket integration provides container state, CPU/RAM metrics, restart-loop and memory alerts, and a live log viewer drawer.
- **Probe targets and in-app alerts:** Supports ICMP, TCP, and HTTP targets with 7-day uptime percentages, inline edit, enable/disable toggles, presets, N-failure debouncing, gateway/ISP dependency suppression, daily per-device quota alerts, and sustained speed alerts.
- **Command Palette and backup:** Global `Cmd+K` / `Ctrl+K` quick jump across tabs, devices, domains, containers, and actions. Exports and imports sanitized JSON backups (device labels, service rules, probe targets, and non-secret settings).
- **Branding and CasaOS support:** Custom Kinetix SVG/PNG/ICO icon suite, web manifest, inline pre-JS boot mark, animated preloader, and `x-casaos` Compose metadata for `network_mode: host`.
