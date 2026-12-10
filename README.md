# Frostbyte

Frostbyte is a server health dashboard with a pixel-art snowman as its status indicator. It reads CPU load, disk usage and uptime from its host. Under sustained CPU load it pauses new diary jobs and resumes after the host cools down. Its developer dashboard shows what happened and lets you demonstrate the same recovery policy with a labelled simulation.

The Python app runs on an exe.dev Linux VM. When configured, Trigger.dev runs a background task that turns recovery results into a short recap. The live readings, dashboard and local demo run with Python alone.

See the [frontend handoff](docs/frontend-handoff.md) for the browser API and demo flow, and the [sponsor setup](docs/sponsor-setup.md) for the VM and background worker. The [demo script](docs/demo-script.md) has the 60-second walkthrough for judges.

## Run locally

Requires Python 3.10 or later. From the repository root:

```sh
python3 server.py
```

Open <http://127.0.0.1:8000>. On Windows, use `py -3 server.py` if `python3` is unavailable. CPU and system uptime come from Linux `/proc`. On other hosts the UI shows unavailable CPU and reports app age.

## Diary and recovery

Frostbyte writes a short diary entry every minute. Its five most recent entries are stored in `.data/notes.json`. Use `--note-interval 10` to shorten the wait during a demo.

When CPU is at or above 80% for two consecutive samples, Frostbyte pauses new diary jobs. It resumes after three samples at or below 55%. The two thresholds prevent the worker from repeatedly stopping and starting when load hovers around the limit.

Click **Simulate an overload** to queue three reports on the server. A fixed CPU trace drives a separate instance of the same recovery policy. The reports stay queued during the pause, then run and display their results. The live panel continues showing measured host vitals throughout the demo.

### AI incident responder

When the model variables below are set, Frostbyte asks the model what to do at two moments: when live CPU recovery pauses the diary, and when the disk is still at 90% after the cache cleanup. It sends a bounded snapshot: vitals, recent event titles and the names and CPU share of the busiest processes. The model answers with JSON, and Frostbyte runs the answer only if it is one of these actions:

| Action | Effect |
| --- | --- |
| `stop_burn` | Stops the live CPU burn processes |
| `pause_diary` | Holds diary jobs for 60 seconds |
| `purge_cache` | Deletes expired reports from the report cache |
| `none` | Does nothing |

Anything else, or an unreadable answer, is discarded. The threshold recovery above keeps running either way, and each model decision appears in the timeline with its reason. The responder runs at most once every 30 seconds. Process names are untrusted text, so the prompt treats the snapshot as data and the action list is the real safety limit.

### Developer dashboard

Open <http://127.0.0.1:8000/developer/> to see live CPU and disk usage, a two-minute history chart, the recovery action timeline and the simulation queue. **Burn real CPU (10s)** starts child processes on the host so the live recovery and the AI responder react to measured load. It allows one burn at a time with a 30 second cooldown, and the API answers `429` with `Retry-After` when it is busy. Run the simulation and watch the timeline record the pause, the resume and the completed reports. A downloadable JSON report is available for 15 minutes when it can be cached.

On a diary API failure, Frostbyte writes a built-in note and records when it starts using the fallback. It records when the model responds again. At 90% disk usage, Frostbyte checks its generated report cache, removes expired reports, and measures free space again. The cache holds up to five reports, and Frostbyte reports if the volume still needs attention.

The dashboard can be viewed by anyone with access to the site. Its recovery feed contains aggregate readings and action summaries. The simulated workload is labelled in the timeline and uses an isolated queue.

## Run on exe.dev

Clone the repository onto the VM and run `python3 server.py --host 0.0.0.0 --port 8000`. Point the VM's HTTPS proxy at port 8000. Open the URL on a phone and confirm the UI reflects live vitals. See the [exe.dev proxy docs](https://exe.dev/docs/proxy).

### Optional AI diary

The built-in diary works immediately. To enable an AI voice, set the following environment variables before starting the app:

| Variable | Value |
| --- | --- |
| `FROSTBYTE_LLM_BASE_URL` | An OpenAI-compatible base URL, for example `https://llm.int.exe.xyz/v1` on an attached exe.dev VM |
| `FROSTBYTE_LLM_MODEL` | A model that supports chat completions, as listed by the endpoint's `/models` API |
| `FROSTBYTE_LLM_API_KEY` | Set only if the endpoint requires a bearer token |

The same variables switch on the AI responder.

The background job falls back to a built-in note if the model is unavailable. See the [exe.dev LLM integration docs](https://exe.dev/docs/integrations-llm).

## Split the work

| Workstream | Code | Demo goal |
| --- | --- | --- |
| Snow globe and mobile UI | `public/style.css`, `public/index.html`, sprite | Looks good on a phone and clearly changes mood |
| Vitals and recovery | `pet.py` | Explain the measurements and demonstrate pause and resume |
| Diary and sponsor integration | `pet.py` diary job | Show one generated note or the built-in fallback |
| Deploy and rehearse | `server.py`, VM setup | Stable URL and a 30-second demo |

Run `python3 -m unittest discover -s tests` to check the thresholds, recovery, responder, routes and Trigger.dev client. Run `npm test` in `trigger-worker` to check the recap task.
