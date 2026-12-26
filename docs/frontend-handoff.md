# Private home UI

The single page uses #pet, #monitor and #developer. The old /developer/ link redirects to the developer view. All routes are loopback-only and all POSTs require the matching browser Origin.

| Route | Contract |
| --- | --- |
| GET /api/state | Host vitals, diary, service results, Docker inventory, network, incidents, alerts, XP, preferences, peers and latest daily report |
| GET /api/history?days=1 | Up to 30 days of metrics. Use 1, 7 or 30. Points contain Unix seconds, CPU %, RAM %, disk %, received B/s and sent B/s. Availability covers completed probes only. |
| GET /api/summary | Numeric subset for peers with a local port forward |
| GET /api/diagnostics | Worker state, simulation, events and optional Trigger.dev status |
| GET /api/report | Current diagnostic export, recent events and rolling report |
| GET /api/diagnostic-report | Latest simulation report, if still cached |
| POST /api/poke | Increment the interaction counter |
| POST /api/demo | Queue the isolated synthetic trace |
| POST /api/settings | Partial JSON changes to name, theme, hat, cpu, ram, disk, watts or tariff |
| POST /api/recover | JSON service name and boolean confirm. Server decides eligibility and resolves the target locally. |
| POST /api/ask | JSON question for local Ollama. Falls back to factual metrics. |

The system sampler and diary worker are independent of the service monitor. The demo changes its own queue and never supplies readings to the service monitor. The monitor only exports aggregate counts for log matches and optional API activity. Keep raw logs, service secrets, paths and Docker environment variables out of responses.

Run tests/browser.py from the repository root after installing Playwright and Chromium for the browser smoke test.

Use `/api/state?view=pet`, `?view=monitor` or `?view=developer` for the active screen. Only the companion needs network rates, only Monitor requests Docker and peers, and only Developer loads event history and the daily report. A request with no view retains the full response. Inventory refreshes asynchronously, so the first result can show Checking. Peer summaries never trigger a second inventory request.

Monitor and full state add `drives` on the existing polling cycle. Windows keys are `C:` and `D:`. Fields are `total` and `free` in bytes, physical `disk` number, `readBps` and `writeBps` in bytes per second, and opt-in `temperatureC` and `failurePredicted`. Missing measurements are null. Other platforms return an empty object.

Each service can have a daily `maintenanceWindow`. A scheduled pause has `maintenance: true` and `ok: null`. A failed TLS or Nextcloud check can still set `maintenance: true` with `ok: false` to prevent recovery. Heartbeat activity contains only `ageSeconds` when known. `incident.outageSeconds` and `incident.lastOutageSeconds` count observed time as described in [monitoring](monitoring.md).
