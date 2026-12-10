# Frostbyte frontend handoff

Frostbyte is a practical server dashboard. Its pixel-art snowman makes the state of an exe.dev VM easy to see. The demo story is **healthy VM → queued work → simulated overload → optional worker pauses → work resumes → three completed reports**. Real host readings and the simulated CPU trace are both available throughout.

The frontend work lives under `public/`. Start the backend with `python3 server.py` and open <http://127.0.0.1:8000>. The existing views and API use the same origin. The core demo runs with no key or external service. The optional Trigger.dev recap is an additional result after recovery.

## Browser API

| Request | Data to display |
| --- | --- |
| `GET /api/state` | `vitals`, `recovery`, `demo`, `notes` and `pokes`. Use this for the snowman view. |
| `GET /api/diagnostics` | `vitals`, `recovery`, `demo`, `events`, `diarySource`, `reportAvailable`, `trigger`, `history`, `burn` and `ai`. Use this for the developer dashboard. |
| `POST /api/demo` | Starts one shared simulation. Returns the current `demo` object. Poll to see it progress. |
| `POST /api/burn` | Starts a real, 10 second CPU burn on the host. Returns `{active, retryAfter}`. While a burn is running or cooling down (30 seconds) it returns `429` with a `Retry-After` header and `{error, retryAfter}`. |
| `POST /api/poke` | Increments the pet count and returns `{ "pokes": 1 }` on the first poke. |
| `GET /api/diagnostic-report` | JSON download for the most recent cached demo report. Show the link while `reportAvailable` is true. |

### Live readings and demonstration

- `vitals` has `cpuPercent` (number or `null`), `diskPercent`, `uptimeSeconds`, `uptimeSource` (`server` or `app`) and `mood` (`cozy`, `busy`, `hungry` or `melting`). Use `Unavailable` for null CPU.
- `recovery` has the live worker's `resting` flag and `message`. `events` are newest first and include `{time, source, title, detail}`. `source` identifies demo, live CPU, storage or diary events.
- `demo` has `active`, `status`, `cpuPercent`, `queued`, and `completed`, an array of `{job, result}`. Status progresses through `ready`, `queued`, `paused`, `running`, and `finished`. Label the demo CPU **Simulated CPU**. The demo takes roughly ten seconds, and repeat clicks during a run return the current state.
- Poll every one or two seconds. Keep the last successful readings on screen during a reconnect, and show a retrying status. Use the three server-produced report entries to prove the work finished.

### History, burn and AI responder

- `history` holds up to 120 one-second `{cpu, disk}` readings, oldest first. `cpu` can be `null`. The dashboard draws it as a two-line chart.
- `burn` is `{active, retryAfter}`. Disable the burn button while `active` is true or `retryAfter` is above zero.
- `ai.enabled` says whether a model is configured. When it is, events with `source: "ai"` show the model's chosen action as `AI chose <action>` with its reason, or `AI responder unavailable` when no valid answer came back.

### Optional Trigger.dev recap

The developer API includes `trigger` in this shape:

```json
{
  "status": "completed",
  "source": "simulation",
  "runId": "run_example",
  "summary": "Recovery demo finished. Peak simulated CPU: 94%",
  "writer": "template",
  "message": null
}
```

`status` can be `disabled`, `ready`, `queued`, `running`, `completed`, `failed`, or `unavailable`. `source` is `live`, `simulation`, or `null`. Values start as `null` and fill in as the run progresses. Show the plain-text `summary` only when present. Present a failed or unavailable recap as its own state so that the real VM and queue are still easy to read. `writer` is `model` when an LLM wrote the summary, `template` when the built-in text was used, and `null` until the run completes. `runId` is for matching the run in the sponsor dashboard. The Python server holds the Trigger.dev key.

## Demo acceptance checks

1. Open the app on a phone. Confirm CPU, disk and uptime have clear labels.
2. Start the simulation. Show three reports paused, then running, then completed. Confirm measured CPU is still readable while simulated CPU is shown.
3. Open the developer dashboard and match the queue transitions to the timeline. If the cloud recap is enabled, confirm its status and summary appear after the local work finishes.
