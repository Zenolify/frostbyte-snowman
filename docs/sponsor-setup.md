# Sponsor setup

## exe.dev VM

Create a default Linux VM after applying the event credits. SSH into the address your VM shows, then run:

```bash
git clone https://github.com/Zenolify/frostbyte-snowman.git
cd frostbyte-snowman
python3 server.py --host 0.0.0.0 --port 8000 --note-interval 10
```

If the repo is already on the VM, update `main` from the existing checkout and restart the server. From your laptop, configure the HTTPS proxy, replacing `frostbyte` with the VM's actual name:

```bash
ssh exe.dev share port frostbyte 8000
ssh exe.dev share set-public frostbyte
```

Open the VM's `https://<vm-name>.exe.xyz/` URL on a second device to verify the public demo. For a team-only trial, keep proxy access private. See [exe.dev proxy setup](https://exe.dev/docs/proxy).

On the default VM, Shelley can help verify the run. Point it at the Git checkout and ask it to run the Python tests, start the server, and check `/`, `/developer/`, and `/api/diagnostics`. See [Shelley](https://exe.dev/docs/shelley/intro).

## Trigger.dev recap

1. Apply the event credits in your Trigger.dev account and create a project. Copy its `proj_...` project reference.
2. On a machine with Node.js 22 or newer, run these commands from the Git checkout. The CLI will guide you through login when needed.

   ```bash
   cd trigger-worker
   npm install
   export TRIGGER_PROJECT_REF=proj_replace_me
   npm run deploy
   ```

3. Copy the environment's **secret** API key from Trigger.dev. In the VM shell, set it before launching Frostbyte:

   ```bash
   read -rsp 'Trigger.dev secret key: ' TRIGGER_SECRET_KEY
   printf '\n'
   export TRIGGER_SECRET_KEY
   export FROSTBYTE_TRIGGER_DEMO=1
   python3 server.py --host 0.0.0.0 --port 8000 --note-interval 10
   ```

4. Optional: to have a model write the recap, add `LLM_API_KEY` and `LLM_MODEL` (and `LLM_BASE_URL` for a non-OpenAI endpoint) to the Trigger.dev project's environment variables. The endpoint must be public, because the VM-only exe.dev gateway cannot be reached from Trigger.dev's cloud. Without them the task writes the built-in text, and the summary's `writer` field says which one ran.
5. Run the simulation and check `GET /api/diagnostics` for `trigger.status` and `trigger.runId`. Match the ID to the run in Trigger.dev. A completed run returns a short recap based on the reports generated on the VM.

The task runs after live CPU recovery when the backend is configured. The optional `FROSTBYTE_TRIGGER_DEMO=1` also permits the first completed simulation per server process to submit a cloud recap. Repeated audience clicks can still run the local demonstration. Submit one cloud report at a time. Each cloud response is bounded by a polling deadline and the local recovery loop stays independent.

See the [Trigger.dev quick start](https://trigger.dev/docs/quick-start), [task trigger API](https://trigger.dev/docs/management/tasks/trigger), and [run retrieval API](https://trigger.dev/docs/management/runs/retrieve).
