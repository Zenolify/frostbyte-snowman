# Frostbyte frontend handoff

Frostbyte is a practical server dashboard. Its pixel-art snowman makes the state of an exe.dev VM easy to see. The demo story is **healthy VM → queued work → simulated overload → optional worker pauses → work resumes → three completed reports**. Real host readings and the simulated CPU trace are both available throughout.

The frontend work lives under `public/`. Start the backend with `python3 server.py` and open <http://127.0.0.1:8000>. The existing views and API use the same origin. The core demo runs with no key or external service. The optional Trigger.dev recap is an additional result after recovery.

## Browser API

| Request | Data to display |
| --- | --- |
| `GET /api/state` | `vitals`, `recovery`, `demo`, `notes` and `pokes`. Use this for the snowman view. |
| `GET /api/diagnostics` | `vitals`, `recovery`, `demo`, `events`, `diarySource`, `reportAvailable` and `trigger`. Use this for the developer dashboard. |
| `POST /api/demo` | Starts one shared simulation. Returns the current `demo` object. Poll to see it progress. |
| `POST /api/poke` | Increments the pet count and returns `{ "pokes": 1 }` on the first poke. |
| `GET /api/diagnostic-report` | JSON download for the most recent cached demo report. Show the link while `reportAvailable` is true. |
| `POST /api/diagnosis` | Queues the optional diagnosis on a private VM. Include `X-Frostbyte-Action: 1`. Poll `GET /api/diagnostics` for `diagnosis.status`, `runId`, `summary`, `engine` and `action`. |
| `POST /api/diagnosis/apply?run=<runId>` | Applies the current expired-report cleanup recommendation when `diagnosis.action` is `clean_expired_reports`. Include the same header. |

### Live readings and demonstration

- `vitals` has `cpuPercent` (number or `null`), `diskPercent`, `uptimeSeconds`, `uptimeSource` (`server` or `app`) and `mood` (`cozy`, `busy`, `hungry` or `melting`). Use `Unavailable` for null CPU.
- `recovery` has the live worker's `resting` flag and `message`. `events` are newest first and include `{time, source, title, detail}`. `source` identifies demo, live CPU, storage or diary events.
- `demo` has `active`, `status`, `cpuPercent`, `queued`, and `completed`, an array of `{job, result}`. Status progresses through `ready`, `queued`, `paused`, `running`, and `finished`. Label the demo CPU **Simulated CPU**. The demo takes roughly ten seconds, and repeat clicks during a run return the current state.
- Poll every one or two seconds. Keep the last successful readings on screen during a reconnect, and show a retrying status. Use the three server-produced report entries to prove the work finished.

### Optional Trigger.dev recap

The developer API includes `trigger` in this shape:

```json
{
  "status": "completed",
  "source": "simulation",
  "runId": "run_example",
  "summary": "Recovery demo finished. Peak simulated CPU: 94%",
  "message": null
}
```

`status` can be `disabled`, `ready`, `queued`, `running`, `completed`, `failed`, or `unavailable`. `source` is `live`, `simulation`, or `null`. Values start as `null` and fill in as the run progresses. Show the plain-text `summary` only when present. Present a failed or unavailable recap as its own state so that the real VM and queue are still easy to read. `runId` is for matching the run in the sponsor dashboard. The Python server holds the Trigger.dev key.

## Demo acceptance checks

1. Open the app on a phone. Confirm CPU, disk and uptime have clear labels.
2. Start the simulation. Show three reports paused, then running, then completed. Confirm measured CPU is still readable while simulated CPU is shown.
3. Open the developer dashboard and match the queue transitions to the timeline. If the cloud recap is enabled, confirm its status and summary appear after the local work finishes.
