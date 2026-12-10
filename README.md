# homelab-watchdog

An independent watcher for a homelab on a Waveshare ESP32-P4-ETH (wired Ethernet / PoE, no WiFi).
It checks ten core services every sixty seconds and alerts Discord directly from the board,
so you get notified even if your servers are down.

**It has no wake function.** The firmware only checks services and sends alerts. It cannot wake, power on,
power off or restart any other machine: there is no Wake-on-LAN, no magic packet and no power control in it,
and CI fails if wake code appears (`tests/check_config.py`). If wake is ever added, it must only act on
signed, time-limited requests.

## Contents

<!-- toc -->

1. [What it does](#what-it-does)
2. [Screenshot](#screenshot)
3. [Quick start](#quick-start)
4. [Usage](#usage)
5. [Configuration](#configuration)
6. [How it works](#how-it-works)
7. [Report to warden](#report-to-warden)
8. [Security](#security)
9. [Tests and CI](#tests-and-ci)
10. [Status and limits](#status-and-limits)
11. [Roadmap](#roadmap)
12. [Licence and credits](#licence-and-credits)

<!-- tocstop -->

## What it does

- Checks ten core targets every 60 s via TCP connect or DNS query:

  | Target | Address | Check type |
  |---|---|---|
  | Uptime Kuma | 192.0.2.10:3001 | TCP connect |
  | NAS (SSH :22) | 192.0.2.10:22 | TCP connect |
  | Reverse proxy (:80) | 192.0.2.10:80 | TCP connect |
  | Node 1 Proxmox (:8006) | 192.0.2.20:8006 | TCP connect |
  | Node 2 Proxmox (:8006) | 192.0.2.30:8006 | TCP connect |
  | Agents (Caddy :443) | 192.0.2.40:443 | TCP connect |
  | Password vault (:8000) | 192.0.2.50:8000 | TCP connect |
  | Router (:80) | 192.0.2.1:80 | TCP connect |
  | DNS blocker (:3053) | 192.0.2.1:3053 | Raw DNS A-query |
  | Internet (Cloudflare) | 1.1.1.1:443 | TCP connect |

- Three consecutive failures per target triggers a **DOWN** alert to Discord #alerts;
  the next successful check sends a **RECOVERED** notification with approximate downtime.
- Sends each cycle to an Uptime Kuma push monitor (mutual watch: Kuma alerts if the
  watchdog itself dies), and optionally pings an off-site dead-man switch.
- Optionally reports each cycle to warden's heartbeat (status JSON over https), so warden shows
  what the independent watcher sees and alerts when the watchdog itself goes quiet.
- Runs a read-only local status page (login required) with live status metrics, individual
  target states and the device IP/MAC address.

## Screenshot

<!-- Capture from the watchdog's web UI -->
![homelab-watchdog status page — shows ten targets monitored, 8 up, 2 down, no alerts queued](docs/status-page.png)

## Quick start

1. Install ESPHome and flash the firmware over USB.
2. Configure secrets (Discord webhook + optional Kuma / dead-man switch).
3. Plug in Ethernet — the board appears on the network within a minute.

```bash
pip install esphome==2026.9.1   # or: pipx install esphome==2026.9.1
cd homelab-watchdog
esphome run homelab-watchdog.yaml
```

Select the USB serial port when prompted. The first ESP-IDF build downloads several gigabytes of toolchain
and may take some time. After flashing completes, plug in the Ethernet cable — USB power also works.

Within about a minute the board obtains a DHCP lease and posts `🛡️ watchdog online` to the Discord channel.
Verify success by checking that Discord receives an online message listing the number of monitored targets.

After the initial flash, reserve a DHCP entry on your router for the board's MAC address (shown in
the serial logs and on the status page) so it always gets the same IP. Subsequent OTA updates use the
network directly: `esphome run homelab-watchdog.yaml --device <board-ip>`.

## Usage

**View alerts.** Watch the Discord #alerts channel for DOWN and RECOVERED messages from the `homelab-watchdog`
bot. Alerts that arrive while the internet is unreachable are queued (up to twenty) and replayed once
connectivity returns.

**Check live status.** Open the board's web UI at `http://<board-ip>/` (digest login, user `admin`).
The dashboard shows sensor readings for targets-down count, queued alerts, cycles completed, uptime, and
individual status strings for every monitored service.

**Restart the board.** Power-cycle it, or re-flash with `esphome run --device <board-ip>`. The web page has
no Restart button: the button is internal so the page has no admin action.

## Configuration

Create a `secrets.yaml` file on your own machine (it is gitignored):

```
cp secrets.yaml.example secrets.yaml
```

Fill in the values below. Never commit `secrets.yaml`.

| Key | Required | Description |
|---|---|---|
| `discord_webhook` | Yes | Webhook URL for the Discord alert channel (POST messages here) |
| `kuma_push_url` | Optional | Base push-monitor URL for Uptime Kuma (without query parameters) |
| `deadman_url` | Optional | Off-site dead-man switch ping URL |
| `deadman_token` | Optional | Token parameter for the dead-man switch endpoint |
| `ota_password` | Yes | Long random string used for authenticated ESPHome OTA updates |
| `web_password` | Yes | Password for the board's local web status page (login user is `admin`) |
| `warden_heartbeat_url` | Optional | warden heartbeat push URL; must be `https://`. Leave `""` to turn off |
| `warden_heartbeat_token` | Optional | warden API token (`wdn_…`) sent as `Authorization: Bearer`. Leave `""` to turn off |

## How it works

The firmware runs two main components: an ESPHome YAML configuration (`homelab-watchdog.yaml`) that wires up
the board's hardware peripherals, and a custom C++ component (`watchdog.h`) that implements the monitoring logic.

The ethernet link establishes before the watchdog task starts. The watchdog task runs independently in its own
FreeRTOS context, cycling through ten targets every 60 seconds. Each target check uses either a non-blocking
TCP socket with a select() timeout (3 seconds) or a UDP-based raw DNS query to AdGuard Directives
(2 seconds timeout). Failure detection requires three consecutive missed checks per target before firing.

The ESP-IDF framework handles all network I/O. SSL/TLS for the Discord webhook uses ESP-IDF's CA bundle
via `esp_http_client` with certificate chain validation. Alert delivery queues to memory when offline and
flushes on reconnect with a twelve-second inter-message delay to respect Discord rate limits.

```mermaid
flowchart LR
    subgraph HW["ESP32-P4-ETH"]
        PHY["IP101 Ethernet PHY\nGPIO51 power, GPIO50 clk"]
        CPU["ESP32P4 @ 360 MHz\n16 MB flash, ESP-IDF v5.x"]
    end

    subgraph Net["Homelab network"]
        Kuma["Uptime Kuma\n192.0.2.10:3001"]
        NAS["NAS :22 SSH"]
        NPM["Nginx Proxy Mgr :80"]
        P1["Proxmox Node 1\n192.0.2.20:8006"]
        P2["Proxmox Node 2\n192.0.2.30:8006"]
        Caddy["Agents / Caddy :443"]
        Vault["Vaultwarden :8000"]
        Router["Router :80"]
        AG["AdGuard :3053 DNS"]
        Cloudflare["Internet · 1.1.1.1 :443"]
    end

    subgraph External["Off-board"]
        Disc["Discord webhook\n#alerts channel"]
        KumaM["Uptime Kuma\npush monitor"]
        DM["Dead-man switch\noff-site ping"]
        WD["warden heartbeat\n(optional)"]
    end

    CPU -- HTTPS POST --> Disc
    CPU -- HTTP GET --> KumaM
    CPU -- ping --> DM
    CPU -- HTTPS POST status --> WD
    CPU -- TCP/DNS --> Kuma & NAS & NPM & P1 & P2 & Caddy & Vault & Router & AG & Cloudflare
    PHY <--> CPU
```

### Project structure

```
homelab-watchdog/
├── homelab-watchdog.yaml     # ESPHome config (hardware, sensors, web server)
├── watchdog.h                # Custom C++ monitoring component (task, checks, queue, alerts)
├── heartbeat_json.h          # warden heartbeat body (plain C++, unit-tested on a PC)
├── secrets.yaml.example      # Template: fill in URLs and passwords, never commit this file
├── requirements-ci.txt       # Pinned ESPHome + PyYAML for CI and local checks
├── tests/
│   ├── check_config.py       # Hardening checks + `esphome config` / `compile` with dummy secrets
│   ├── test_heartbeat_json.cpp
│   └── ci-secrets.yaml       # Dummy secrets for CI (nothing real)
├── .github/workflows/ci.yml  # check + compile jobs, actions pinned by commit hash
├── .gitignore                # Excludes secrets.yaml and build artifacts
├── CHANGELOG.md
├── LICENSE                   # GNU AGPL v3
└── README.md                 # This file
```

## Report to warden

When `warden_heartbeat_url` and `warden_heartbeat_token` are set, the board sends one `POST` per cycle
(every 60 s) after the Kuma push:

```
POST <warden_heartbeat_url>
Authorization: Bearer <warden_heartbeat_token>
Content-Type: application/json

{"schema":"homelab-watchdog/heartbeat-v1","source":"homelab-watchdog","kind":"watcher","state":"up",
 "uptime_s":3600,"cycle":60,"queued_alerts":0,"targets_total":10,"targets_down":1,
 "note":"9 of 10 targets up",
 "targets":[{"name":"Router (:80)","host":"192.0.2.1","port":80,"state":"up","fails":0}, ...]}
```

- `state` per target is `up`, `failing` (1–2 misses), `down` (3 or more) or `waiting` (not checked yet).
- The board refuses a plain `http://` URL, so the token never crosses the LAN in clear.
- A failed post is logged and dropped; the next cycle sends a fresh report. Nothing is queued.
- warden's heartbeat today only pulls (it signs in to each box over SSH). It needs a small push endpoint
  to accept this report; until that exists, leave both settings empty.

## Security

- **Status page.** Plain HTTP on port 80, digest auth (the password is never sent on the wire), page assets
  served from flash (`local: true`), no firmware upload (`ota: false`), no admin buttons. It is meant for the
  LAN only: do not port-forward or reverse-proxy it.
- **Firmware updates.** ESPHome OTA with `ota_password`. Images are not signed: anyone with the password
  and LAN access can flash the board. Signed images need ESP-IDF secure boot, which burns eFuses and can't be
  undone, so it is not turned on here.
- **No other way in.** No `api:`, no `captive_portal:`, no WiFi, no MQTT. CI checks all of the above.
- **Known gaps.** Secrets sit in flash without flash encryption. The Kuma push URL (and its token) goes over
  http if your Kuma URL is http. Targets are compiled in. The alert queue keeps the newest 20.

## Tests and CI

```bash
pip install -r requirements-ci.txt
python3 tests/check_config.py              # hardening checks + unit tests + esphome config
python3 tests/check_config.py --compile    # also a full firmware build (slow the first time)
```

Both run on a scratch copy with `tests/ci-secrets.yaml`, so your own `secrets.yaml` is never touched.
`.github/workflows/ci.yml` runs the same two steps on every push and pull request.

## Status and limits

Verified 2026-10-13 against a live homelab (all ten targets reachable at their configured addresses).
Verified again by running `esphome config homelab-watchdog.yaml` locally — configuration builds without errors.

- Ten distinct targets (nine TCP + one DNS). Failure threshold: three consecutive misses per target.
- Cycle interval: 60 seconds fixed. Inter-target delay: 50 ms between successive checks.
- Alert queue capacity: twenty messages (oldest dropped first). No persistence across reboots.
- Network requirements: IPv4 wired LAN only (no WiFi). Outbound HTTPS to Discord (port 443),
  outbound HTTP to Kuma push endpoint (typically port 3001), outbound HTTPS to dead-man switch.
- RAM overhead: approximately five megabytes compiled on the ESP32-P4 with 16 MB flash.

**Known limitations:**

- Single-board scope: monitors the local network from one device. No distributed coverage.
- No MQTT transport. Alerts only go to Discord via webhook, unless internet is available for queue flush.
- No TLS client certificate support on the ESP-IDF stack for private endpoints beyond standard CA verification.

**Degraded operating modes:**

- Internet unreachable → alerts queue in RAM, heartbeat to Kuma stops, status page still serves locally.
- Kuma unavailable → watchdog continues monitoring and alerts unaffected.
- Dead-man switch down → watchdog continues monitoring; only the off-site keep-alive is skipped.

## Roadmap

| Item | Notes | Priority |
|---|---|---|
| MQTT transport | Publish status to a local MQTT broker as a fallback when internet is unreachable | Medium |
| Target config in EEPROM | Allow adding/removing targets without re-flashing | Low |
| SMTP email alerts | Add a second alert channel alongside Discord for redundancy | Low |

## Licence and credits

Written by Denzel for THEC1LAB. Licensed under the GNU Affero General Public License v3.0.

Hardware reference: Waveshare ESP32-P4-ETH (Waveshare product page / datasheet).
Framework: ESP-IDF v5.x on the Espressif ESP32-P4 processor.
