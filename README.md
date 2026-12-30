<p align="center">
  <img src="frontend/public/kinetix-icon.png" width="76" height="76" alt="Kinetix icon" />
</p>

<h1 align="center">Kinetix</h1>

<p align="center">
  Self-hosted homelab network monitor that works with any router, with optional integrations for Xiaomi MiWiFi, OpenWrt, MikroTik RouterOS, AsusWRT / Merlin, and SNMP v2c gateways.
</p>

Kinetix runs in a single Docker container (~55 MiB RAM on x86_64) with FastAPI, SQLite in WAL mode, and a static React + Vite + Tailwind CSS frontend. LAN discovery, AdGuard Home DNS activity and blocking, latency probes, Speedtest Tracker, host vitals, Docker log inspection, and backups work with any router out of the box.

## Router Compatibility

| Provider | ID | WAN Speed | Per-Device Usage | Wi-Fi Signal | Device Names | Internet Pause | WAN Info |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: |
| Xiaomi MiWiFi | `miwifi` | Yes | Yes | Yes | Yes | Yes | Yes |
| OpenWrt (`/ubus`) | `openwrt` | Yes | — | Yes | Yes | — | Yes |
| MikroTik RouterOS v7+ | `mikrotik` | Yes | — | Yes | Yes | Yes | Yes |
| AsusWRT / Merlin | `asuswrt` | Yes | — | Yes | Yes | — | Yes |
| SNMP v2c (pfSense, OPNsense, Ubiquiti, TP-Link, etc.) | `snmp` | Yes | — | — | — | — | Yes |
| None (server interface only) | `none` | Fallback | — | — | — | — | Public IP |

Select and test your router under **Events and settings → Router integration**. Without a router integration, Kinetix falls back to the server network interface (`/proc/net/dev`) and public IP lookup (`ipinfo.io`).

## Features

- **Live speed and bandwidth history:** Real-time whole-network download/upload speeds over WebSocket from any supported router provider (plus per-device bandwidth on Xiaomi MiWiFi), with 90-day hourly rollups across session, 1h, 3h, 6h, 12h, 1d, 1w, 1m, and custom date slabs with CSV export.
- **ISP session and Speedtest Tracker:** Shows current ISP, ASN, public/WAN IP, CGNAT status, and PPPoE uptime. Pulls measurements from a local Speedtest Tracker instance to compare delivered speeds against your package baseline.
- **Active services (AdGuard Home):** Streams `/control/querylog` and `/control/stats`, maps domains to service labels, shows exact accessed hostnames per device, and offers one-click global Allow / Block buttons without modifying client-scoped `$client=` rules.
- **Content blocking and custom block page:** Whole-network and per-device blocking for adult/NSFW sites (Parental filter + HaGeZi NSFW blocklist), Safe Search, 9 service category bundles (social media, streaming, gaming, messaging, gambling, AI tools, shopping, DNS bypass prevention), custom blocked domains, and a customizable `/blocked` webpage with AdGuard `custom_ip` redirect mode support. Automatically exempts the homelab host and Docker networks (`172.16.0.0/12`) via AdGuard Home's persistent `Homelab` client so container integrations (such as WordPress Facebook and Google Analytics calls) stay unaffected, blocks accidental restrictions on infrastructure IPs, and warns when devices bypass AdGuard DNS (with a one-click `Block iCloud Private Relay` action).
- **Device inventory and controls:** Periodic ARP/ping discovery with vendor lookup, router hostname sync, Ethernet / 2.4 GHz / 5 GHz band and signal %, one-click internet pause/resume, per-device AdGuard service blocking, DNS bypass detection, 24-hour device activity strips, 5-packet ping, reverse DNS, and Wake-on-LAN.
- **Host vitals and Docker logs:** Reads `/proc` and `/sys` directly for CPU, temperature, RAM, disk usage, and AC/battery status (useful on laptop servers). Monitors containers via `/var/run/docker.sock:ro` with a clickable log drawer (100/250/500 lines), restart-loop alerts, and memory-cap warnings.
- **Probe targets and alerts:** ICMP, TCP, and HTTP probes with 7-day uptime %, inline editing, presets, N-failure debouncing, gateway/ISP dependency suppression, daily per-device quota alerts, and sustained speed alerts.
- **Quick navigation and backup:** Global `Cmd+K` / `Ctrl+K` command palette across tabs, devices, domains, containers, and actions. Sanitized JSON backup export and restore for device labels, service rules, probe targets, and non-secret settings.

## Screenshots

Public and ISP IP addresses are redacted in the screenshots below.

### Overview
![Kinetix Overview](docs/screenshots/overview.png)

### Bandwidth Usage
![Kinetix Bandwidth Usage](docs/screenshots/bandwidth.png)

### Active Services
![Kinetix Active Services](docs/screenshots/activity.png)

### Devices
![Kinetix Devices](docs/screenshots/devices.png)

## Tech Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, `httpx`, `aiosqlite`, WebSockets
- **Database:** SQLite in WAL mode (persistent `./data/netmon.db`)
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS v4, Phosphor Icons, Geist sans
- **Deployment:** Single Docker container (`network_mode: host`, `NET_RAW` + `NET_ADMIN`, read-only Docker socket)

## Quick Start

1. Clone the repository and create your `.env` file:
   ```bash
   git clone https://github.com/tahsinulmohsin/kinetix.git
   cd kinetix
   cp .env.example .env
   ```
2. Edit `.env` with your LAN interface, subnet, gateway IP, admin password, and a random `SESSION_SECRET`.
3. Build and start with Docker Compose:
   ```bash
   docker compose up -d --build
   ```
4. Open `http://<SERVER_LAN_IP>:8090` and sign in.

### CasaOS Integration

`docker-compose.yml` includes an `x-casaos` metadata block (`port_map: "8090"`, `scheme: http`, `index: /`, custom Kinetix icon) so CasaOS shows the tile and opens the web UI directly even while running with `network_mode: host`.

Update `labels.icon` and `x-casaos.icon` in `docker-compose.yml` if your server uses a different LAN IP or port.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_PORT` | `8090` | HTTP port bound on the host |
| `ADMIN_USER` | `admin` | Initial dashboard username |
| `ADMIN_PASSWORD` | `changeme-netmon` | Initial dashboard password (change in `.env` or Settings) |
| `SESSION_SECRET` | — | Random secret used to sign HMAC-SHA256 session cookies |
| `LAN_INTERFACE` | `enp1s0` | Host network interface used for ARP scans and fallback bandwidth |
| `LAN_SUBNET` | `192.168.31.0/24` | Subnet scanned for device discovery |
| `GATEWAY_IP` | `192.168.31.1` | Default router/gateway IP |
| `ADGUARD_URL` | `http://127.0.0.1:8080` | AdGuard Home web UI base URL |
| `ADGUARD_USER` / `ADGUARD_PASS` | `""` | AdGuard Home credentials (also editable in Settings) |
| `ROUTER_PROVIDER` | `miwifi` | Router provider (`miwifi`, `openwrt`, `mikrotik`, `asuswrt`, `snmp`, or `none`) |
| `ROUTER_URL` | `http://192.168.31.1` | Router URL or SNMP host/IP |
| `ROUTER_USERNAME` | `""` | Router username (used by OpenWrt, MikroTik, AsusWRT) |
| `ROUTER_PASSWORD` | `""` | Router admin password (also editable in Settings) |
| `ROUTER_WAN_IFACE` | `""` | Optional WAN interface name or SNMP interface index |
| `ROUTER_SNMP_COMMUNITY` | `public` | SNMPv2c read community string (excluded from backup exports) |
| `WAN_CAPACITY_MBPS` | `200` | ISP plan baseline for charts and Speedtest comparisons |
| `METRICS_RETENTION_DAYS` | `7` | Raw telemetry retention (hourly bandwidth rollups kept 90 days) |

Speedtest Tracker URL/token (`http://127.0.0.1:5454` default), daily per-device quota (`15 GB` default), and sustained speed alert thresholds (`80 Mbps` for `3 min` default) are configurable under **Events and settings**.

## Security

- Intended for LAN and WireGuard VPN access only.
- Passwords use `scrypt` hashing; sessions use HMAC-SHA256 `HttpOnly` cookies.
- Router PPPoE credentials returned by `xqnetwork/wan_info` and `pppoe_status` are ignored and never stored or logged.
- JSON backup exports omit passwords, API tokens, and host-specific network keys (`gateway_ip`, `lan_subnet`).

## License

[MIT](LICENSE)
