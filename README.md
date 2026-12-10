# Frostbyte

A pixel-art snowman with a real server for a heart. CPU usage changes its mood, disk fullness crowds its snowbank, and server uptime is its age. Tap **Poke Frostbyte** to make it bounce.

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

### Add a new automatic fix

Define one symptom, one recovery action and one check that tells you it worked. Start with actions the app already owns. For example, if the diary provider fails, use the built-in note and record that the fallback was used. If storage is high, show an alert and identify the app's own cache or temporary files. A future cleanup can limit itself to a known cache directory and verify free space afterwards.

## Run on exe.dev

Clone the repository onto the VM and run `python3 server.py --host 0.0.0.0 --port 8000`. Point the VM's HTTPS proxy at port 8000. Open the URL on a phone and confirm the UI reflects live vitals. See the [exe.dev proxy docs](https://exe.dev/docs/proxy).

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
