# Frostbyte · Home companion

A private Windows or Linux server monitor with a pixel companion. The Python app runs locally with no required accounts, packages or cloud workers.

## Start on the server

1. Install Python 3.10 or later. Extract or clone this branch on the computer you want to monitor.
2. On Windows, double-click **Start-FrostByte.cmd**. On Linux, run `python3 server.py`. Leave the process running.
3. Open [Frostbyte](http://127.0.0.1:8000) on that computer. The default checks expect Immich on 2283 and Jellyfin on 8096. Missing services will show failures.
4. To change the checks, copy [home.example.json](home.example.json) to `home.json`, remove unused entries, set your actual local ports and restart. Use `{"services":{}}` for host-only monitoring. The sample uses placeholder names and a placeholder domain.

Frostbyte listens on loopback only. It has no public or guest view and does not authenticate local users. Use it on a trusted computer. Keep its port private. For a remote session, use a trusted SSH tunnel forwarding the same port on both ends. The dashboard rejects forwarded HTTP headers and mismatched hosts. The Caddy check monitors a separate site, without publishing this dashboard.

## Explore

- **Companion** shows a winter snowman, spring fox, summer penguin, autumn cat or neon robot. Pet the character, change daylight and particles or enter full screen. Your browser's local hour sets automatic light. Weather is decorative. The character reacts to resource pressure, failures, recovery, low overnight load and supported media activity.
- **Customise** saves the name, scene, accessory, CPU/RAM/disk thresholds and electricity inputs locally. Earn 1 XP per healthy minute and 5 XP after a confirmed recovery following a container action. The first greeting badge and pet counter reset on app restart.
- **Monitor** charts 24 hours, 7 days or 30 days, with successful check percentages, latency, Docker resource readings and optional peers. The power estimate uses average watts × 168 hours ÷ 1,000 × pence per kWh ÷ 100. Enter a measured average for a meaningful estimate.
- **Developer** shows incidents, service policies, local reports, recovery controls, the diary worker and its separate overload simulation. Download diagnostics locally and review the contents before sharing. Use the current report for fresh figures. The daily report is a snapshot at the first check of each local calendar day and initially has little history.

## Readings and integrations

Host vitals update every second and service checks run roughly every 15 seconds, even with the browser closed. Network counters update every 15 seconds while idle and every two seconds while the companion is visible. Docker inventory and peer summaries are fetched on demand by Monitor or a full state request, at most once a minute across tabs. Recovery uses fresh checks independently of this display cache.

Hidden tabs stop polling and drawing. Companion refreshes every five seconds. Monitor checks for pending inventory every two seconds, then refreshes its status every 15 seconds and history every minute. Developer uses five seconds normally and one second during the recovery demo. The companion starts with **Motion off**. It redraws on a change of scene, mood, accessory or hour and when you pet it. Click **Motion off** to enable low-frame-rate weather and character animation for the current page. The browser’s reduced motion preference keeps the scene static.

Storage covers the volume containing the data directory. Network totals include non-loopback virtual interfaces, which can count the same traffic twice. Charts average samples in time buckets. Unobserved time is excluded from availability.

All service checks connect to 127.0.0.1. Configure optional secrets as environment variables before starting. The app does not load .env files.

| Integration | Setup |
| --- | --- |
| Immich | /api/server/ping. IMMICH_API_KEY adds asset totals and storage. Set jobsPath for a compatible job-count endpoint. New assets are the positive difference between consecutive totals. |
| Jellyfin | /health. JELLYFIN_API_KEY adds playing sessions and transcode counts. |
| Nextcloud | /status.php. NEXTCLOUD_AUTH is username and app password separated by a colon for quota usage. Optional syncStatusFile points to JSON written by your sync client or script, e.g. `{"updated":1797000000,"failures":0}` with Unix seconds. |
| Caddy site | Set domain, HTTPS port and path. Checks the local TLS certificate and HTTP response, with a warning at 14 days. This cannot measure public internet reachability. |
| Tinsel FM | /api/health on port 3000 by default in the example. Shows app availability and Spotify client configuration. Playback is private to Tinsel FM. |
| Other HTTP | Set kind to http and specify port and path. Successful responses or redirects count as available. |
| Other servers | Run Frostbyte on a distinct port such as 8101 on the other server. Forward local port 8101 to its loopback port 8101 over a trusted connection. Add `"peers":{"Studio":8101}` at the top level. Only the summary is polled. A tunnel to the full app is privileged. |
| Docker | Install the Docker CLI with access to the intended local engine. The app uses the current Docker context. Inventory works without recovery permissions in home.json. |
| Discord | FROSTBYTE_DISCORD holds a discord.com webhook URL. Sends alert changes, incident and recovery messages. Set sendDaily to true to include the daily report. Leave unset to keep messages local. |
| Local AI | FROSTBYTE_OLLAMA_MODEL names an installed model served by Ollama at 127.0.0.1 port 11434. Receives a summary and your question. It cannot take server actions. If unavailable, the report uses recorded metrics. |

Only use API keys for trusted local ports. Optional metric errors do not count as service outages. The original optional diary integration uses FROSTBYTE_LLM_BASE_URL, FROSTBYTE_LLM_MODEL and optionally FROSTBYTE_LLM_API_KEY. Enabling it sends aggregate vitals to that endpoint. See [legacy integrations](docs/sponsor-setup.md) for optional Trigger.dev recaps.

## Recovery rules

The default policy is **observe**. A failed check never provides a container name or command. Only an explicit container binding in the local configuration can enable an action. Do not enable recovery for databases, storage or intentionally stopped services.

| Policy | After three consecutive failures |
| --- | --- |
| observe | Record an incident. For a configured container, inspect state and count error-like lines in the last 60 log lines. |
| approve | Also offer a confirmation button to start a stopped container or restart a running one. Active sessions could be interrupted. |
| auto | Also permit automatic start of a created or exited container. A running container requires explicit review. |

A fresh probe runs before the action. The monitor limits attempts to two per incident with a five-minute cooldown. Two consecutive passing checks close an incident. After restarting Frostbyte, three fresh failures are required again. Switch back to observe before planned maintenance. The dashboard does not offer arbitrary commands, host reboot or media cleanup.

The separate diary worker pauses at two CPU samples of at least 80% and resumes after three at or below 55%. User alert thresholds are independent of this policy. At 90% disk usage, only expired simulation reports are eligible for storage cleanup.

## Local data and tests

The default .data directory holds the five most recent diary entries, cached simulation reports and a SQLite database. Samples, service checks and event history roll off after 30 days. Settings, progress, latest daily report and incident budgets persist. Use FROSTBYTE_DATA_DIR and FROSTBYTE_CONFIG to override local paths. Keep data, secrets and config outside public/.

Run `python -m unittest discover -s tests -v`. The CI workflow also runs a disposable Chromium session on Linux. See the [browser contract](docs/frontend-handoff.md) for endpoints and test instructions.
