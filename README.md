# FrostByte

Your home server, with a little personality.

FrostByte is a lightweight, self-hosted dashboard for Windows and Linux. It monitors your computer and the services running on it, keeps a history of their health, and gives you a pixel-art companion that reacts when something changes.

No cloud account, subscription or extra Python packages are required. Everything runs on your own server.

## Get started in a few minutes

### Windows (recommended for a Windows home server)

1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/) if it is not already installed.
2. [Download FrostByte](https://github.com/Zenolify/frostbyte-snowman/archive/refs/heads/main.zip) and extract the ZIP to a folder on the **server computer**, not your everyday laptop.
3. Double-click `Start-FrostByte.cmd`.
4. Keep the terminal open and visit **[http://127.0.0.1:8000](http://127.0.0.1:8000)** in a browser on the server.

You can also clone the repository with Git and run `py -3 server.py` from its folder.

### Linux

```sh
git clone https://github.com/Zenolify/frostbyte-snowman.git
cd frostbyte-snowman
python3 server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) on the server, or use the private remote-access instructions below.

FrostByte keeps collecting readings while the browser is closed, as long as its Python process is running. Closing the terminal stops the application. It does not install itself as a Windows service or start automatically at boot.

## What you can see

| View | What it does |
| --- | --- |
| **Companion** | A reactive snowman, fox, penguin, cat or robot, with custom scenes and accessories |
| **Monitor** | Host resource usage, service health, response latency, history, Docker readings and optional peer summaries |
| **Customise** | Change appearance, alert thresholds and electricity-cost inputs |
| **Developer** | View incidents, diagnostics, recovery controls, daily reports and the separate recovery simulation |

The Monitor view shows history over 24 hours, 7 days or 30 days. History builds up after you start FrostByte, so the first launch will not contain a month's worth of data.

## Access your server information remotely

FrostByte is private by design. It listens only on the server's loopback address (`127.0.0.1`), not on your LAN or the public internet.

### Option 1: Remote Desktop (easiest on Windows)

Connect to your server using your existing, trusted Remote Desktop setup. On the server's desktop, open the browser and go to [http://127.0.0.1:8000](http://127.0.0.1:8000). This requires no changes to FrostByte.

### Option 2: SSH tunnel (use your own laptop's browser)

If your server already has a securely configured SSH server, and your laptop can reach it through your private network or a trusted VPN, open a terminal on your laptop:

```sh
ssh -N -L 8000:127.0.0.1:8000 username@server-address
```

Replace `username` and `server-address` with your server's SSH account and reachable private address or hostname. Keep the SSH session open, then visit [http://127.0.0.1:8000](http://127.0.0.1:8000) in your laptop's browser. Closing the tunnel disconnects remote access without stopping FrostByte on the server.

Use the same port on both ends of the tunnel. If port 8000 is occupied, start FrostByte with `--port 8100` and change both tunnel ports and the browser URL to 8100.

**Important:** FrostByte has no built-in login and assumes that anyone who can reach its port is trusted. Do not forward port 8000 on your router, publish it through a reverse proxy or expose it directly through a public domain. It rejects forwarded HTTP headers and unexpected hostnames. Use your existing private access method instead.

## Add your services

FrostByte checks Immich (port 2283) and Jellyfin (port 8096) by default.

To customise what it monitors:

1. Copy [home.example.json](home.example.json) to `home.json` in the same FrostByte folder.
2. Remove any services you don't run and change ports where necessary.
3. Restart FrostByte.

For a simple Immich and Jellyfin setup, your `home.json` can contain:

```json
{
  "services": {
    "Immich": {
      "kind": "immich",
      "port": 2283
    },
    "Jellyfin": {
      "kind": "jellyfin",
      "port": 8096
    }
  }
}
```

For host monitoring only, use `{"services": {}}`.

All service checks connect to the same host at `127.0.0.1`. API keys are optional and should be supplied through environment variables, not committed to Git. FrostByte does not load `.env` files.

### Supported integrations

| Integration | Configuration and additional readings |
| --- | --- |
| Immich | `/api/server/ping`; optional `IMMICH_API_KEY` for asset and storage totals; optional `jobsPath` for compatible job-count endpoints |
| Jellyfin | `/health`; optional `JELLYFIN_API_KEY` for playback sessions and transcodes |
| Nextcloud | `/status.php`; optional `NEXTCLOUD_AUTH` (username:app-password) for quota; optional `syncStatusFile` for sync status |
| Caddy | Set your site's domain, local HTTPS port and path to check the TLS certificate and response; warns at 14 days to expiry |
| Tinsel FM | `/api/health`; checks availability and Spotify client configuration, not private playback |
| HTTP | Check a local path, optionally require an exact status and a UTF-8 content marker |
| TCP | Test whether a local port accepts connections |
| Heartbeat | Check the age of a small local JSON timestamp from an existing job |
| Docker | Install the Docker CLI and configure access to the intended local engine; inventory needs no recovery policy |
| Discord | Optional `FROSTBYTE_DISCORD` webhook URL for alerts and incidents; set `sendDaily` to true for daily reports |
| Local AI | Optional `FROSTBYTE_OLLAMA_MODEL` for an installed Ollama model on loopback port 11434; it can answer questions but cannot execute actions |
| Other servers | Run FrostByte on another host, establish a trusted tunnel to its distinct port, and add e.g. `"peers":{"Studio":8101}` to your local configuration |

A Caddy check measures the site locally; it does not prove availability from the public internet. Optional metric errors do not count as service outages. For Nextcloud sync reports, a compatible script can write JSON such as `{"updated":1797000000,"failures":0}` (Unix seconds).

### Monitor disks and custom checks

On Windows, open **Monitor** for C: and D: capacity and per-physical-disk read and write rates. Wait for two checks to see rates. Optional temperature and failure prediction are off by default.

See [Windows verification and check examples](docs/monitoring.md) for drive mapping, the optional `driveHealth` flag, daily maintenance windows, outage durations and heartbeat files. Checks remain local and use the existing polling cycle.

### Optional read-only MCP

A separate, authenticated [MCP server](docs/mcp.md) can share a short-lived summary with compatible local assistants. It is off by default. The dashboard needs no extra packages and never starts the MCP process. The server provides one tool, `get_health`, with no controls or arbitrary inputs. It does not connect a ChatGPT account.

## How automatic recovery works

FrostByte starts in **observe** mode. It records issues without restarting your containers.

An explicit local container binding is required before a service can be eligible for recovery.

| Policy | After three failed checks |
| --- | --- |
| `observe` | Record an incident; inspect a configured container's state and count error-like lines in its last 60 log lines |
| `approve` | Offer a confirmation button to start a stopped container or restart a running one |
| `auto` | Allow automatic start of a created or exited container; running containers still require approval |

Recovery requires a fresh probe, is limited to two attempts per incident, and has a five-minute cooldown. Two consecutive passing checks close an incident. Restarting FrostByte requires three fresh failures before attempting recovery again.

Do not enable recovery for databases, storage or intentionally stopped services. Restarting a service could interrupt users. Switch back to observe before planned maintenance. FrostByte does not offer arbitrary shell commands, host reboot or media cleanup.

The separate diary worker pauses after two CPU readings of at least 80% and resumes after three readings at or below 55%. The simulation uses an isolated queue; it does not create a real server overload. At 90% disk usage, only expired simulation reports are eligible for cleanup.

## Make it yours

Choose a seasonal scene, accessory, name, daylight setting and particles. The companion reacts to resource pressure, service failures, recovery, quiet overnight periods and supported media activity. Earn XP for healthy minutes and confirmed recovery. The first greeting badge and pet counter reset when the application restarts.

Enter your measured average power draw and electricity tariff for a weekly estimate:

`average watts × 168 ÷ 1,000 × pence per kWh ÷ 100`

This is an estimate, not a power-meter reading.

### Lightweight monitoring

- Host vitals update every second; service probes roughly every 15 seconds.
- Network counters update every 15 seconds while idle and every two seconds while the companion is visible.
- Docker inventory and peer summaries load on demand, cached for up to a minute across tabs.
- Hidden browser tabs stop polling and drawing. Motion is off by default and reduced-motion preferences are respected.
- The companion refreshes every five seconds; Monitor refreshes status every 15 seconds and history every minute; Developer normally refreshes every five seconds (one second during the simulation).

The companion, history charts, disk threshold and report cleanup still use the data directory's volume. Network totals include non-loopback virtual interfaces and can double-count traffic. Charts average samples into time buckets and exclude unobserved time from availability.

## Your data

FrostByte stores its SQLite database and recent diary notes in `.data/` by default. Sample, check and event history rolls off after 30 days. Settings, progress, the latest daily report and incident budgets persist.

- Set `FROSTBYTE_DATA_DIR` to change the data directory.
- Set `FROSTBYTE_CONFIG` to use a different configuration file.
- Keep data, configuration and secrets outside `public/`.
- The daily report is a snapshot at the first check of each local calendar day. Use the current report for fresh readings.

The optional original AI diary uses `FROSTBYTE_LLM_BASE_URL`, `FROSTBYTE_LLM_MODEL` and optionally `FROSTBYTE_LLM_API_KEY`. Enabling it sends aggregate readings to the configured endpoint. Optional Discord and external AI integrations are not required for local operation. Review diagnostic downloads before sharing them.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| The launcher closes or Python is not found | Install Python 3.10+ and run the launcher from a terminal to see the error |
| The page does not open | Confirm FrostByte is running and that port 8000 is available |
| Immich or Jellyfin shows offline | Verify the service is running on the same server and check its configured port |
| I cannot open the dashboard from another device | Use Remote Desktop or the SSH tunnel described above; direct LAN access is not supported |
| There is no history yet | Leave FrostByte running to collect readings |
| Docker does not appear | Check that the Docker CLI can access your intended local engine |

## Development

Run the automated tests from the repository folder:

```sh
python -m unittest discover -s tests -v
```

CI also runs a disposable Chromium session. See the [browser and API handoff](docs/frontend-handoff.md) and the [optional legacy sponsor integrations](docs/sponsor-setup.md).

FrostByte began as a Christmas hackathon project and evolved into a private home-server companion.
