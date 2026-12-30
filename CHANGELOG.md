# Changelog

## v1.2.4 — 2026-12-31

### Fixed
- **Per-device global settings inheritance:** `set_adguard_client_policy()` now resets `use_global_settings` back to `true` when both per-device `parental_enabled` and `safe_search.enabled` are off, preventing devices from staying silently exempt from global Parental Control or Safe Search.
- **Dual-stack custom block page IP:** `set_adguard_blocking_mode("custom_ip")` and `PUT /api/blocking/page` now support `blocking_ipv6` (auto-detecting the host's non-loopback IPv6 address when blank) and flush AdGuard's DNS cache when switching modes.

### Added
- **Inherited status labels and IPv6 redirect field:** Content blocking shows `Inherited (Blocked)` / `Inherited (On)` on per-device safety cards when global policy applies, and adds a Redirect IPv6 address field under Custom blocked webpage.

## v1.2.3 — 2026-12-31

### Fixed
- **NSFW blocklist reload:** Calling `set_adguard_nsfw_blocklist(True)` now triggers `POST /control/filtering/refresh` so re-enabling HaGeZi NSFW loads its ~310k rules immediately instead of remaining at `0` rules until the next scheduled refresh.
- **Stale DNS cache:** Global, per-device, and custom-website blocking updates now call `POST /control/cache_clear` on AdGuard Home so policy changes apply immediately.
- **Dual-stack per-device rules:** Per-device AdGuard client policies, blocked services, and custom `$client=` website rules now include each device's IPv6 addresses from `ip -6 neigh show` alongside its IPv4 address.

### Added
- **IPv6-preserving diagnostics banner:** Content blocking checks `/etc/resolv.conf`, AdGuard `dns_addresses`, and recent querylog clients to flag router IPv6 DNS bypass and Docker bridge NAT mode, and documents the IPv6-preserving fix (keeping IPv6 enabled on the router). Also warns if AdGuard Home protection or filtering is paused.

## v1.2.2 — 2026-12-31

### Changed
- **iCloud Private Relay toggle:** Added a dedicated Block / Allow toggle card for `icloud_private_relay` in Content blocking (supports both entire-network and per-device scopes), a two-way Block / Allow button in the DNS bypass banner, and a per-device quick toggle in the Device drawer. Kept iCloud Private Relay allowed globally unless the user turns blocking on.

## v1.2.1 — 2026-12-31

### Fixed
- **Homelab and Docker DNS exemption:** Automatically enforces `use_global_settings: false`, `filtering_enabled: false`, `parental_enabled: false`, `safebrowsing_enabled: false`, `safe_search.enabled: false`, `use_global_blocked_services: false`, and `blocked_services: []` on AdGuard Home's persistent `Homelab` client across `127.0.0.1`, `::1`, the detected host LAN IP, `172.21.0.1`, and `172.16.0.0/12` (with bridge-gateway fallback if CIDR syntax is rejected). Runs on startup and before global blocking changes so Docker containers (such as WordPress using Facebook Pixel/Conversions API and Google Analytics/Tag Manager) are exempt from global blocklists, custom rules, and service blocks while preserving all existing AdGuard `user_rules`.
- **Protected-device guardrails:** Blocks per-device content blocking, website blocks, service blocks, and internet pause requests targeting the homelab server, Docker subnets, gateway, or user-configured exempt IPs (HTTP 400 in the API; disabled controls in the UI).

### Added
- **Homelab protection status card:** Content blocking displays live protection status, diagnostic issues, a one-click `Protect homelab now` button, and an inline editor for additional exempt IPs or CIDRs (`POST /api/blocking/homelab-exemption/enforce`).
- **DNS bypass warning in Content blocking:** Flags online devices bypassing AdGuard Home (for example via iOS IPv6 DNS, Limit IP Address Tracking, or iCloud Private Relay), lists the fix steps, and adds a one-click `Block iCloud Private Relay` button when not yet enabled.

## v1.2.0 — 2026-12-31

### Added
- **Content blocking (entire network and per device):** New **Content blocking** tab powered by AdGuard Home with switches for Adult & Pornographic Websites (Parental filter), HaGeZi NSFW domain blocklist (global), and Force Safe Search.
- **Service category bundles:** One-click Block all / Unblock all cards for Adult & Dating, Social Media, Streaming & Video, Gaming, Messaging, Gambling & Betting, AI Tools, Shopping, and DNS Bypass Prevention (iCloud Private Relay), with expandable per-service toggles and search across all 142 AdGuard services.
- **Custom blocked websites:** Add or remove domain rules for the entire network (`||{domain}^$important`) or a specific device (`||{domain}^$client='{ip}',important`) with optional reason tags, preserving unrelated `$client=` rules and comments.
- **Custom blocked webpage (`/blocked`):** Public, XSS-escaped dark-mode block page displaying the custom headline, message, blocked domain, reason, and footer, with a live WYSIWYG editor, accent color picker, and AdGuard DNS `custom_ip` redirect mode switch (includes copyable redirect URL and Nginx Proxy Manager setup note).
- **Device drawer integration:** Added quick Adult websites and Safe Search switches plus a shortcut to open full per-device blocking rules.

## v1.1.0 — 2026-12-30

### Added
- **Multi-router provider architecture:** Refactored router polling into a pluggable provider package (`backend/app/workers/routers/`) supporting **Xiaomi MiWiFi**, **OpenWrt** (`/ubus` JSON-RPC), **MikroTik RouterOS v7+** (REST API), **AsusWRT / Merlin** (`appGet.cgi`), **SNMP v2c** (pure-Python async UDP client for pfSense, OPNsense, Ubiquiti, TP-Link, Linux gateways, and SNMP-capable routers), and **None** (server network interface mode).
- **Dynamic router settings UI:** Added a router type selector, capability pills, provider-specific credential/interface fields, and live connection testing under **Events and settings**.
- **Counter-rate fallback and capability gating:** Providers without instant speed fields compute bytes/sec from cumulative RX/TX counters; internet pause controls disable cleanly on providers without pause support.

### Changed
- Clarified documentation and UI copy to show Kinetix works with any router out of the box (LAN discovery, AdGuard Home activity/blocking, latency probes, host vitals, Docker logs, Speedtest Tracker, and backup/restore require no router API).
- Kept `router_provider` defaulted to `miwifi` so existing Xiaomi setups continue working with zero reconfiguration.
- Masked `router_snmp_community` alongside `router_password` and excluded both from JSON backup exports.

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
