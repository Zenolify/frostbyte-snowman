# frostbyte-snowman

A pixel-art snowman with a real server for a heart.

Frostbyte lives on a Linux VM. Its dashboard shows CPU, memory, disk usage and uptime every two seconds. Pet the snowman, inspect its diary, or watch it melt and recover as CPU usage changes.

## Try the dashboard

The [private interactive preview](https://frostbyte-snow-station.dualgrain2.chatgpt.site) runs on sample data. On your own VM, open the root URL for real telemetry or add `?demo=1` to rehearse in the browser. Demo controls never contact the server.

1. Click **Simulate spike** with **Auto-fix** on. Frostbyte melts. After two high readings, the repair bay pauses diary work.
2. Watch **Recent activity** until **Diary resumed** appears. Open **Field log** and filter by **Repairs** to show both decisions.
3. To demonstrate **Fix me** yourself, turn Auto-fix off, replay a spike, wait for the second high reading, then click **Fix me**. Recovery still happens automatically.

## Original snow globe and AI diary

The dashboard uses the original top-hat sprite, shared poke count, recovery rules and diary. The original snow globe is available at `/index.html`. Both views use the same live pet. The last five notes stay in `.data/notes.json`; existing notes are loaded at startup. Open **Field log** to read new diary entries alongside repair events. Use `--note-interval 10` to shorten the local diary interval for a demo. On non-Linux hosts, unavailable CPU or memory readings show a dash and the dashboard labels app age.

To give Frostbyte an AI voice, attach exe.dev’s LLM integration to the VM. Add `FROSTBYTE_LLM_BASE_URL=https://llm.int.exe.xyz/v1` and `FROSTBYTE_LLM_MODEL` set to a chat model listed by the gateway to the station environment, then restart the service. Set `FROSTBYTE_LLM_API_KEY` only for endpoints that require it. The diary falls back to a built-in sentence on model errors. Shelley's deployment role is separate from this runtime voice. [exe.dev LLM integration](https://exe.dev/docs/integrations-llm).

## Live station

On Linux with Python 3.10 or newer, run `python3 server.py` and open <http://127.0.0.1:8000>. The collector and automatic repair run even with the browser closed. To enable manual controls on a temporary local run, set `FROSTBYTE_OPERATOR_KEY` in the server environment and enter that value when the dashboard asks. The service installer generates this key automatically.

| Reading | What Frostbyte does |
| --- | --- |
| Two consecutive CPU readings at or above 80% | Auto-fix pauses Frostbyte's own diary writer. With auto-fix off, **Fix me** performs the same action. |
| Three consecutive CPU readings at or below 55% while paused | Resumes the diary and records the recovery. External workloads may keep the VM hot. |
| Memory at or above 90% or disk at or above 85% | Shows an advisory and an uneasy mood. |
| No fresh readings for ten seconds | Shows the connection problem and disables repair controls. |

The diary normally saves one short metrics entry per minute. Samples come from Linux `/proc` and the filesystem holding the pet’s data. Recent samples stay in memory. SQLite keeps the last 250 events, repair state and the latest diary minute across restarts. The dashboard displays the last 32 events.

## Put Frostbyte on exe.dev

Use the hackathon VM name wherever the commands below say `YOUR-VM`.

1. Use the VM assigned to your team, or create one under your event account with `ssh exe.dev new --json`. Keep its VM name, SSH destination and HTTPS URL.
2. Link GitHub from the exe.dev Integrations page and select the private **Zenolify/frostbyte-snowman** repository. From your computer, attach it to the VM and select the app port.

   ```sh
   ssh exe.dev integrations add github --name frostbyte-code --repository Zenolify/frostbyte-snowman --attach vm:YOUR-VM --readonly
   ssh exe.dev share port YOUR-VM 8000
   ```

3. SSH to the destination exe.dev returned. On the VM run the following commands.

   ```sh
   cd ~
   git clone https://github.int.exe.xyz/Zenolify/frostbyte-snowman.git
   cd frostbyte-snowman
   sh deploy/install.sh
   systemctl --user status frostbyte.service
   curl -fsS http://127.0.0.1:8000/api/status
   ```

   While the dashboard pull request is open, run `git switch feature/frostbyte-station` in the cloned checkout before running the installer.

   The user service serves on port 8000 and restarts on failure. On hosts where user services stop after the last logout, enable lingering for your service user with `sudo loginctl enable-linger "$(whoami)"`. A foreground alternative is `python3 server.py`. Run one instance per station database.

4. Open the VM's HTTPS URL. **Live station** and the VM hostname confirm the data source. For manual controls, get the operator key in your own SSH terminal with `sed -n 's/^FROSTBYTE_OPERATOR_KEY=//p' ~/.config/frostbyte/station.env` and enter it in the dashboard. For an audience rehearsal open the same URL with `?demo=1`. The exe.dev proxy is private by default. Screen-sharing the dashboard works with that setting.

Official references for [VM creation](https://exe.dev/docs/api), [private GitHub access](https://exe.dev/docs/integrations-github) and [proxy ports](https://exe.dev/docs/proxy).

## Give Shelley a job

Shelley is the coding agent that comes with the default exeuntu VM. Open its private interface at `https://YOUR-VM.shelley.exe.xyz/`. After attaching the repo, give it this prompt.

> Set up Zenolify/frostbyte-snowman on this VM. Use the attached GitHub integration to clone it into ~/frostbyte-snowman if needed. Follow the exe.dev section of its README. Start the user service, verify /api/status returns mode live and two different sample timestamps, and give me the dashboard URL. Keep generated station keys in their private config file.

The runtime repair is a small local rule, so a Shelley session can be closed while Frostbyte continues operating. [Shelley documentation](https://exe.dev/docs/shelley/intro).

## Connect the optional Trigger.dev diary bot

The included `frostbyte-diary` task runs once per minute. It calls a single diary endpoint on the VM. The VM checks the current repair state before writing. Pause, resume and vitals continue locally if Trigger.dev is unavailable.

1. Create a Trigger.dev project and copy its project ref. In your VM's `~/.config/frostbyte/station.env`, change `FROSTBYTE_DIARY=local` to `FROSTBYTE_DIARY=trigger`, then run `systemctl --user restart frostbyte.service`.
2. From your own computer generate a VM-scoped proxy token.

   ```sh
   ssh exe.dev ssh-key generate-api-key --vm=YOUR-VM --label=frostbyte-diary
   ```

3. In the target Trigger.dev environment, set the following secrets. Use the diary key from the same VM config file. The operator key is for the dashboard only.

   | Variable | Value |
   | --- | --- |
   | `FROSTBYTE_URL` | The station's HTTPS VM URL |
   | `FROSTBYTE_DIARY_KEY` | The VM's diary key |
   | `EXE_VM_TOKEN` | The VM-scoped proxy token |

4. In a repo checkout with Node.js 22 or newer, run these commands in a Bash shell. In PowerShell set the project ref using `$env:TRIGGER_PROJECT_REF="proj_..."`.

   ```sh
   cd integrations/trigger
   npm ci
   export TRIGGER_PROJECT_REF=proj_your_project_ref
   npm run check
   npx trigger.dev login
   npm run deploy
   ```

5. Open `frostbyte-diary` in Trigger.dev and inspect its next scheduled run. **Diary entry saved** should appear in the VM's field log in the same minute. A paused station returns **Diary paused**. Retries are deduplicated within the scheduled minute. Late deliveries are skipped. To switch back, set the VM driver to `local`, restart the station and disable the Trigger.dev schedule.

Official references for [scheduled tasks](https://trigger.dev/docs/tasks/scheduled) and [VM-scoped HTTP tokens](https://exe.dev/docs/https-tokens-for-vms).

## Checks

Run `npm test` from the repo root on Linux with Python 3.10+ and Node.js 22+. Tests cover real Linux metrics, the authenticated HTTP routes, concurrent diary deliveries, restart persistence, both repair paths and the browser demonstration. Run `npm ci && npm run check` in `integrations/trigger` for the optional Trigger.dev adapter.

For four teammates, one person can own the habitat and mood, one the collector and repair rules, one the Shelley/VM setup and one the Trigger.dev task and demo rehearsal.
