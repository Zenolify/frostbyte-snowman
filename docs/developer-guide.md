# Developer guide

Start with the feature you want to change. The repository keeps the Python modules at the root so the console, desktop launcher and Windows bundle can share the same imports. Browser assets live in [public](../public/). Keep configuration, databases, logs and credentials outside that directory.

## Where to make a change

| Task | Start here | Check with |
| --- | --- | --- |
| Change a page or a chart | [index.html](../public/index.html) and [app.js](../public/app.js) | [Browser tests](../tests/browser.py) and [mobile tests](../tests/browser_mobile.py) |
| Add an HTTP route | [server.py](../server.py) — Handler.parse_request, do_GET and do_POST | [Access tests](../tests/test_access.py) |
| Change a service probe | [checks.py](../checks.py) for validation and [integrations.py](../integrations.py) for the probe | [Station tests](../tests/test_station.py) |
| Change how readings are saved | [station.py](../station.py) — Station.sample and _transaction | [Runtime tests](../tests/test_v2_runtime.py) |
| Change chart ranges or uptime | [chart_history.py](../chart_history.py) for queries and caching, [insights.py](../insights.py) for traffic and disk estimates | [Chart tests](../tests/test_chart_history.py) |
| Change incident rules or reports | [station.py](../station.py) for open and close rules, [incident_timeline.py](../incident_timeline.py) for annotations, [health_reports.py](../health_reports.py) for historical comparisons | [Incident guide](incidents.md) and [report tests](../tests/test_health_reports.py) |
| Change management permissions | [management_access.py](../management_access.py) and Handler.management_request | [Route tests](../tests/test_management_routes.py) |
| Change install or startup behaviour | [installed_serverbyte.py](../installed_serverbyte.py), [desktop.py](../desktop.py) and [setup_wizard.py](../setup_wizard.py) | [Setup guide](setup.md) and [Windows checks](windows5.md) |

## Follow one chart from sample to screen

1. **Startup.** In server.py, main loads the configuration and takes the recovery lock when needed. serve creates the Pet and Station objects, starts workers and binds the loopback HTTP listener.
2. **Sampling.** Station.run collects service readings outside the database lock. Station.sample records samples, checks and events in SQLite. Keep slow network and device operations outside the transaction.
3. **Read.** The browser requests `/api/history?days=7`. Handler.send_history calls Station.history, which holds the station lock while History.read uses its existing SQLite connection. The handler removes private drive data from viewer responses.
4. **Draw.** In public/app.js, charts checks the active page and selected range before rendering. The live range uses Station.live_history, a separate in-memory buffer. See the [browser contract](frontend-handoff.md) before changing response fields.

### Why the chart cache has two lifetimes

A chart response can be reused for 15 seconds. Each new sample invalidates that response. The disk forecast and long-range service totals can still reuse complete hours. At 10:25, a 24-hour window has two changing parts, yesterday from 10:25 to 11:00 and today from 10:00 to 10:25. The 23 full hours between them stay fixed until 11:00.

History refreshes the two partial hours on demand. It drops the shared totals on an hour change, retention cleanup or a backdated write into a completed hour. Future code that modifies older readings must also invalidate them. When a range exceeds 100 historical service names, a full query preserves all results. Dashboard uptime has a separate five-minute cache.

## Change a management action safely

Handler.management_request checks the caller and holds the access guard through dispatch. A GET uses _management_snapshot. A POST uses _management_action, which checks confirmation and records the request. Keep the Windows and Docker allowlists in [managed_services.py](../managed_services.py) and [managed_docker.py](../managed_docker.py). Test with fake services and assert that denied requests never call a backend.

## Verify a change

Run these commands from the repository root with Python 3.12. On Windows you can substitute `py -3.12` for `python`.

```sh
python -m unittest discover -s tests -p test_chart_history.py
python -m unittest discover -s tests -p test_management_routes.py
python -m unittest discover -s tests
python tests/bench_history.py
```

The benchmark creates an in-memory database with 30 days of synthetic samples and four services. It alternates cold and repeat reads with fresh samples. To compare revisions, run the same benchmark script from each checkout. Compare the response digests first, then the median times. The benchmark measures query work only. It excludes browser rendering, real probes and background resource use.
