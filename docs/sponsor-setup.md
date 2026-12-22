# Sponsor setup

## exe.dev VM

Create a default Linux VM after applying the event credits. Open its terminal or SSH in. Install Frostbyte as a user service so it stays up between terminal sessions:

```bash
git clone https://github.com/Zenolify/frostbyte-snowman.git "$HOME/frostbyte-snowman"
cd "$HOME/frostbyte-snowman"
sudo loginctl enable-linger "$(id -un)"
install -Dm644 deploy/frostbyte.service "$HOME/.config/systemd/user/frostbyte.service"
systemctl --user daemon-reload
systemctl --user enable --now frostbyte
curl --fail --silent --show-error http://127.0.0.1:8000/api/diagnostics
```

If the repo is already on the VM, update the existing checkout. Once the service is installed, use `systemctl --user restart frostbyte` after a code update and `journalctl --user -u frostbyte -n 50` to check its logs. From your laptop, configure the HTTPS proxy, replacing `frostbyte` with the VM's actual name:

```bash
ssh exe.dev share port frostbyte 8000
```

Open the VM URL shown in exe.dev and visit `/developer/`. The proxy starts private. To share the hackathon demo publicly, run `ssh exe.dev share set-public frostbyte` and verify the URL on a second device. See [exe.dev proxy setup](https://exe.dev/docs/proxy).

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

3. In the environment you deployed to, create a named API key with **Tasks: trigger** and **Runs: read**. In the VM terminal, enter the key at the hidden prompt and restart the service:

   ```bash
   (
     umask 077
     mkdir -p "$HOME/.config/frostbyte"
     read -rsp 'Trigger.dev secret key: ' frostbyte_trigger_key
     printf '\n'
     if [ -n "$frostbyte_trigger_key" ]; then
       printf 'TRIGGER_SECRET_KEY=%s\nFROSTBYTE_TRIGGER_DEMO=1\n' "$frostbyte_trigger_key" \
         > "$HOME/.config/frostbyte/environment"
     fi
   )
   systemctl --user restart frostbyte
   ```

4. On `/developer/`, click **Run simulation**. After the three reports finish, look for **Recovery recap started** and **Recovery recap completed** in the recovery timeline. Match the run ID to the run in Trigger.dev. The same status, ID and summary are available in `GET /api/diagnostics`.

### Development demo

If Trigger.dev requires card verification for a production deployment, you can run the worker on the same exe.dev VM with `npm run dev` from `trigger-worker/`. Use the same project reference and authorize the CLI when prompted. Wait for **Local worker ready** and leave the worker running during the demo. Use a Development API key from that project in the Frostbyte service rather than a Production key. Trigger.dev records the runs, and the development worker on the VM executes the recap.

The task runs after live CPU recovery when the backend is configured. The optional `FROSTBYTE_TRIGGER_DEMO=1` also permits the first completed simulation per server process to submit a cloud recap. Repeated audience clicks can still run the local demonstration. Submit one cloud report at a time. Each cloud response is bounded by a polling deadline and the local recovery loop stays independent.

See the [Trigger.dev quick start](https://trigger.dev/docs/quick-start), [task trigger API](https://trigger.dev/docs/management/tasks/trigger), and [run retrieval API](https://trigger.dev/docs/management/runs/retrieve).

## AI diagnosis on a private VM

Set `FROSTBYTE_DIAGNOSIS=1` in the Frostbyte service environment and restart the service. Keep the exe.dev proxy private while diagnosis is enabled. The **Diagnose issue** button reuses the existing Trigger.dev task and scoped key. The development worker on the VM uses the attached exe.dev model gateway. The optional `FROSTBYTE_AGENT_MODEL`, `FROSTBYTE_AGENT_BASE_URL` and `FROSTBYTE_AGENT_API_KEY` settings belong to the Trigger.dev worker environment.

The agent reads aggregate measurements, recent Frostbyte event titles, and up to five sanitized process names with their lifetime CPU averages. If the model is unavailable, the dashboard labels the rules-based result. A proposed cache cleanup needs a separate click and uses the same expired-report cleanup as Frostbyte's storage recovery.

## Account-free guest demo

Run the guest demo as its own service on port 8001. It uses sample readings, a separate report cache, and the existing recovery simulation. The owner service is on port 8000.

```bash
mkdir -p "$HOME/.config/frostbyte"
printf 'FROSTBYTE_OWNER_URL=https://<vm-name>.exe.xyz:8000/developer/\n' > "$HOME/.config/frostbyte/guest"
install -Dm644 deploy/frostbyte-guest.service "$HOME/.config/systemd/user/frostbyte-guest.service"
systemctl --user daemon-reload
systemctl --user enable --now frostbyte-guest
```

Point the public web proxy at **8001** before enabling public access. Use the authenticated alternate port for the owner dashboard. For a Cloudflare-managed subdomain, create a DNS-only CNAME to the VM's `.exe.xyz` hostname and register the subdomain with exe.dev. See [exe.dev custom domains](https://exe.dev/docs/cnames).
