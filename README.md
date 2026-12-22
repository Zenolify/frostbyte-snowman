# Frostbyte

Frostbyte is a server health dashboard with a pixel-art snowman as its status indicator. It reads CPU load, disk usage and uptime from its host. Under sustained CPU load it pauses new diary jobs and resumes after the host cools down. Its developer dashboard shows what happened and lets you demonstrate the same recovery policy with a labelled simulation.

The Python app runs on an exe.dev Linux VM. When configured, Trigger.dev runs a background task that turns recovery results into a short recap. The live readings, dashboard and local demo run with Python alone.

See the [frontend handoff](docs/frontend-handoff.md) for the browser API and demo flow, and the [sponsor setup](docs/sponsor-setup.md) for the VM and background worker.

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

### Developer dashboard

Open <http://127.0.0.1:8000/developer/> to see live CPU and disk usage, the recovery action timeline and the simulation queue. Run the simulation and watch the timeline record the pause, the resume and the completed reports. A downloadable JSON report is available for 15 minutes when it can be cached.

When Trigger.dev is configured, the same timeline shows the recap run ID and result after the reports finish. Match the ID in the Trigger.dev dashboard to see the run details.

On a diary API failure, Frostbyte writes a built-in note and records when it starts using the fallback. It records when the model responds again. At 90% disk usage, Frostbyte checks its generated report cache, removes expired reports, and measures free space again. The cache holds up to five reports, and Frostbyte reports if the volume still needs attention.

The dashboard can be viewed by anyone with access to the site. Its recovery feed contains aggregate readings and action summaries. The simulated workload is labelled in the timeline and uses an isolated queue.

## Run on exe.dev

Follow the [sponsor setup](docs/sponsor-setup.md) to run Frostbyte as a service on the VM, point its HTTPS proxy at port 8000, and connect the Trigger.dev recap task.

### Optional AI diary

The built-in diary works immediately. To enable an AI voice, set the following environment variables before starting the app:

| Variable | Value |
| --- | --- |
| `FROSTBYTE_LLM_BASE_URL` | An OpenAI-compatible base URL, for example `https://llm.int.exe.xyz/v1` on an attached exe.dev VM |
| `FROSTBYTE_LLM_MODEL` | A model that supports chat completions, as listed by the endpoint's `/models` API |
| `FROSTBYTE_LLM_API_KEY` | Set only if the endpoint requires a bearer token |

The background job falls back to a built-in note if the model is unavailable. See the [exe.dev LLM integration docs](https://exe.dev/docs/integrations-llm).

## Split the work

| Workstream | Code | Demo goal |
| --- | --- | --- |
| Snow globe and mobile UI | `public/style.css`, `public/index.html`, sprite | Looks good on a phone and clearly changes mood |
| Vitals and recovery | `pet.py` | Explain the measurements and demonstrate pause and resume |
| Diary and sponsor integration | `pet.py` diary job | Show one generated note or the built-in fallback |
| Deploy and rehearse | `server.py`, VM setup | Stable URL and a 30-second demo |

Run `python3 -m unittest discover -s tests` to check the thresholds and recovery.
