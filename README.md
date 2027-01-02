<img src="public/serverbyte.png" alt="ServerByte snowman mascot" width="96" align="right">

# ServerByte

ServerByte shows CPU, memory, disk space and service health on a private dashboard.

## Already ran Setup? Open ServerByte

**If you ran `Setup-ServerByte.cmd`, ServerByte lives in the folder you extracted.** Saving settings creates `home.json`. The ZIP version doesn’t add an app to the Start menu.

| Where you are | What to do |
| --- | --- |
| The setup window is still open | Choose **Review changes → Save settings → Open desktop app**. |
| You closed setup | Open the same folder and double-click **`Start-ServerByte.cmd`**. Windows may show it as **Start-ServerByte**. |
| You can’t find the folder | In File Explorer, select **This PC** and search for `Start-ServerByte.cmd`. Right-click the result and choose **Open file location**. Use the extracted folder containing your `home.json`. |
| The window disappeared | Click **^** beside the Windows clock and look for the **snowman**. Click it to restore the window. |
| You installed the Windows `.exe` | Press the **Windows key**, type **ServerByte** and choose **ServerByte**. **ServerByte Setup** opens the settings wizard. |

**Open the dashboard** on the PC running ServerByte at [http://127.0.0.1:8000](http://127.0.0.1:8000). If you're using Remote Desktop, open the link inside the remote session. The link only works while the monitor is running.

**Make a desktop shortcut** for the ZIP version by right-clicking `Start-ServerByte.cmd` and choosing **Send to → Desktop (create shortcut)**. On Windows 11, choose **Show more options** first. Keep the extracted folder in place.

**Need help?** Open **Troubleshoot…** in [ServerByte Setup](docs/setup.md) to check configuration and launch problems. For damaged program files, rerun the trusted same-version [Windows installer](docs/windows5.md) and choose **Repair program files**.

**Moving settings or keeping daily copies?** Open [Configuration backups](docs/configuration.md) in the desktop app. Daily backups are off by default.

## Five-minute Windows quickstart

**Windows installer** — [Check GitHub Releases](https://github.com/Zenolify/ServerByte/releases) for a published installer. If none is listed, use the portable ZIP below. Unsigned Actions builds are for isolated testing. [Installer checks and signing](docs/release-validation.md)

1. [Download the portable ZIP](https://github.com/Zenolify/ServerByte/archive/refs/heads/main.zip). Choose **Extract All** and keep the folder somewhere private. You need [Python 3.10 or newer](https://www.python.org/downloads/windows/) with Tcl/Tk.
2. Open the extracted folder containing `Setup-ServerByte.cmd` and double-click it. Windows may hide the `.cmd` extension.
3. Leave all boxes unchecked for CPU, RAM and drives only. To add services, choose **Check this PC** and tick only those you recognise. New checks are observe-only. Existing recovery permissions are preserved.
4. Choose **Review changes → Save settings → Open desktop app**. In the ServerByte window, choose **Open monitor** for charts or **Settings** for preferences.

### Run without an open terminal

Use `Start-ServerByte.cmd` each time you want to start monitoring. The terminal closes automatically. If the app never appears, check the tray first. If no monitor is running, use `Console-ServerByte.cmd` from the same folder to see any errors. [Windows setup and troubleshooting](docs/setup.md)

- **Minimise or close** the app to keep monitoring in the notification area. Look under the hidden icons arrow beside the clock. Click the snowman to restore the window.
- **Right-click** the snowman for the dashboard, monitor, settings or **Exit ServerByte**. Confirm Exit to stop monitoring. If the tray is unavailable, minimise to the taskbar.
- **Start at sign-in** with the optional [tray task](docs/setup.md#optional-sign-in-startup). No startup change is made automatically. Signing out ends the desktop session.

**Upgrading from the console?** Stop the old monitor with Ctrl+C first and keep your existing `home.json`, `.data` and account environment. Use one instance only. An existing scheduled background task does not acquire a tray icon automatically. For troubleshooting use `Console-ServerByte.cmd`.

**Want a username and password?** Enable [browser sign-in](docs/private-access.md#browser-sign-in) for viewer access, optional local admin controls and 30-minute sessions.

**Using a phone or another computer?** [Set up private viewing](#access-your-server-information-remotely) first. The default local dashboard has full controls. Keep it on a trusted machine.

See [guided private sign-in, authenticator codes and security history](docs/security5.md) and [Windows packaging and tray health](docs/windows5.md).

[Windows upgrade guide](docs/update-centre.md) · [Windows installer and optional boot service](docs/windows5.md) · [Mobile setup](docs/mobile-performance.md) · [Companion guide](docs/companion.md) · [0.3.0 test checklist](docs/test-0.3.0.md)

## What to look for

| View | What you can do |
| --- | --- |
| **Dashboard** | [Personalise the server, layout and service cards](docs/dashboard.md). Check the health score and notifications. |
| **Companion** | Check CPU, memory and storage at a glance. Choose a scene, unlock accessories, earn uptime achievements and float the companion on your desktop. [Companion guide](docs/companion.md). |
| **Monitor** | Select **Live · 1 min** for a rolling minute of CPU, memory, storage use and network traffic. Compare 5 minutes, 15 minutes, 1 hour, 24 hours, 7 days or 30 days of readings. See service response times, observed outages, network traffic and optional Docker inventory. |
| **Diagnostics** | Validate saved configuration, review service checks and incidents, and search event history. Download a report or run an isolated overload simulation from Recovery → Advanced settings. |

Live graphs refresh every two seconds while visible. The first minute can be sparse because idle network samples are 15 seconds apart. Missing readings leave gaps. Service checks keep their configured intervals. Select a longer range to see availability.

History builds while ServerByte runs, even with the browser closed. Gaps in monitoring are excluded from availability. On Windows, allow two samples for [physical disk rates](docs/monitoring.md#read-windows-storage). Unavailable mappings stay blank. Temperature and drive failure prediction depend on hardware and are off by default.

### Find your dashboard tools

- Choose **Edit layout** to reorder, resize or hide widgets. A named local administrator can [save a layout to their account](docs/dashboard.md) and load it on another device.
- Open **Monitor** as a local administrator and choose [Applications](docs/applications.md), [Network map](docs/display.md) or [Incidents](docs/incidents.md). Use **Search or jump to** to reach any of these sections.
- On **Dashboard**, choose [TV mode](docs/display.md) for large readings and rotating service pages. On smaller screens, swipe across a clear area to change views or use the navigation buttons.

### Review health signals on the server

Open **Monitor → Health signals** as a local administrator. Expand [Resources](docs/resource-trends.md), [Network](docs/network-insights.md) or [Service reliability](docs/service-intelligence.md). [Advisories](docs/intelligent-alerts.md) suggest checks without performing recovery. Internet checks, speed tests and optional sensor collection start disabled.

Under **Health report**, choose **Daily**, **Weekly** or **30 days**. Check the sample counts and unknown time before comparing periods. A full 30-day comparison needs 60 days of retained observations. Use **Download CSV** or **Print / Save PDF** to keep a copy. [Read how scores and coverage work](docs/health-reports.md).

## Configure your checks

Use the wizard to **add** common checks, or open **Server settings and backups** on the local Dashboard. The [local admin guide](docs/local-admin.md) covers service editing, peer servers and backups. Edit advanced options in your private `home.json`. Reopen ServerByte to apply changes. Here is a complete example for a fresh installation.

```json
{
  "services": {
    "Immich": {"kind": "immich", "port": 2283, "policy": "observe"},
    "Jellyfin": {"kind": "jellyfin", "port": 8096, "policy": "observe"}
  }
}
```

On Linux, save the example in the project folder and run `python3 server.py --require-config` there. For a host-only dashboard use `{"services": {}}`. Starting without a configuration or the required-config flag uses the built-in Immich and Jellyfin checks.

| Integration | What it checks |
| --- | --- |
| Immich and Jellyfin | Local health. Optional API keys add photo totals, storage, playback and transcoding counts. |
| Nextcloud and Tinsel FM | Service status, with optional quota and sync metrics for Nextcloud. |
| [Minecraft](docs/monitoring.md#minecraft) | The wizard checks TCP on 25565. Configure Java for player counts, version and ping. Bedrock has a separate UDP reachability check. |
| Caddy, HTTP, TCP and [heartbeats](docs/monitoring.md#configure-checks) | Check a local website certificate, response code, content, port or timestamp file. The HTTPS wizard preset only checks TCP on 443. |
| [Kopia and Syncthing](docs/backup-sync.md) | Read snapshot age and peer completion. The wizard's Syncthing preset only checks TCP on 8384. A recent backup does not prove it can be restored. |
| [Alerts](docs/private-access.md#outbound-alerts) | Optional email, ntfy, Discord and an outbound watchdog for detecting total outages. |
| [Read-only MCP](docs/mcp.md) | An optional authenticated process shares a filtered health summary with compatible assistants. It has no recovery controls. |
| [Optional AI and advanced settings](docs/setup.md#advanced-settings) | Local Ollama reports, model-written diary entries and peer summaries. Built-in notes work offline. |

## Access your server information remotely

The dashboard is already a website. You do not need separate hosting. The address `127.0.0.1` always points to the device you are using, so entering it on your phone will not reach the server.

Open the local dashboard and choose **Remote access** to prepare a [private route or an Access-protected Cloudflare Tunnel](docs/remote-access.md).

**For a private website on your phone or laptop** with Cloudflare One and Caddy, follow the [private access guide](docs/private-access.md#existing-cloudflare-one-or-vpn).

1. Enable [viewer authentication](docs/private-access.md#viewer-access) in ServerByte. Set a random viewer password in the server environment and leave the admin password unset for read-only access. Restart and verify the login prompt locally.
2. Use an approved private HTTPS hostname on Caddy on the same server. Forward to `127.0.0.1:8000` with the exact configured private Host and the header rules in the guide. Keep the site off public interfaces.
3. Restrict the private route through Cloudflare Access to your account and enrolled devices. This requires private DNS and routing. WARP alone is insufficient.
4. On an authorized device, connect to your private network, open the HTTPS hostname and sign in as `viewer`. Check that **Monitor** works and that access fails from an unauthorized device.

**For occasional access**, use an existing trusted Remote Desktop session and open the local dashboard on the server. If you already have private SSH access, enable viewer authentication first. On your client, replace `username` and `server-address` and run the following command. Keep the session open and use the same dashboard address as on the server.

```sh
ssh -N -L 127.0.0.1:8000:127.0.0.1:8000 username@server-address
```

SSH forwarding appears local to ServerByte. Leave the admin password unset for viewer-only access. Keep the dashboard listener on loopback. For a published hostname, use the Access-protected Cloudflare Tunnel described in the remote access guide.

## Recovery and privacy

- **Observe** records incidents. **Approve** requires confirmation. **Auto** may start an explicitly bound, created or exited Docker container after three failures and a fresh check. A running container requires approval to restart.
- Recovery permits two attempts per incident with a five-minute cooldown. Keep databases, storage and intentionally stopped services on observe. See [recovery limits](docs/monitoring.md#docker-recovery-and-resource-limits) before granting Docker access.
- [Server management](docs/management.md) covers local Windows controls, maintenance windows, domain reminders, access permissions and desktop configuration history.
- [Managed Docker](docs/managed-docker.md) gives local administrators an opt-in panel for container health, restart activity, local image drift, allowed actions and recent redacted logs.
- Keep `home.json`, backups and `.data/` outside `public/`. Protect them with account permissions. Use environment variables for credentials and review diagnostic exports before sharing.
- Upgrading from FrostByte? Keep your existing data folder. Update shortcuts that point to `Start-FrostByte.cmd` to use `Start-ServerByte.cmd`. Existing `FROSTBYTE_*` settings still work. Matching `SERVERBYTE_*` values take precedence.

## Troubleshooting

| Symptom | First step |
| --- | --- |
| I cannot find Setup-ServerByte | Use the ZIP linked at the top, choose **Extract All** and open the inner folder containing `server.py`. |
| Setup cannot find Python or Tk | Check your Python installation includes Tcl/Tk. See [setup help](docs/setup.md). |
| Setup refuses to save | Check JSON syntax, required credentials and folder permissions. Reopen setup after editing the file. |
| Dashboard will not open | Read the console message. Stop duplicate copies. If port 8000 is occupied, run `py -3 server.py --require-config --port 8100` and use port 8100 locally. |
| A service appears offline | Verify its port and protocol on the server. Some services need time to start after Windows sign-in. |
| Docker or D: is unavailable | Host monitoring still works. Check the local engine, account permissions and whether the drive is mounted. |

## Stop or uninstall

Choose **Exit ServerByte**, or press **Ctrl+C** in console mode. If you imported a task, disable it, end its running instance and delete only that ServerByte task. Open setup and choose **Uninstall…** to remove its unchanged startup export. Archive the portable folder with your configuration, backups and `.data/` intact. [Full removal and rollback instructions](docs/setup.md#stop-or-uninstall) cover custom paths.

The wizard uses local detection hints. Actual drive mapping, Docker permissions, login startup and private routing still need verification on your machine. See [Windows checks](docs/setup.md#windows-verification), [security and limits](docs/hardening.md) and the [developer guide](docs/developer-guide.md). See [AGENTS.md](AGENTS.md) for repository rules.
