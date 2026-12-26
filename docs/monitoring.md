# Disk and service monitoring

## Read Windows storage

Open Monitor. Each fixed volume shows free and total capacity in decimal GB and its used percentage. Missing D: leaves the C: row intact. The original Storage chart, disk threshold, companion and report cleanup continue to use the data directory's volume.

FrostByte reads the [volume's disk extent](https://learn.microsoft.com/en-us/windows/win32/api/winioctl/ni-winioctl-ioctl_volume_get_volume_disk_extents) and joins its disk number to the Windows PhysicalDisk [counter arrays](https://learn.microsoft.com/en-us/windows/win32/api/pdh/nf-pdh-pdhgetrawcounterarrayw). Read and write rates average the difference between two samples, normally about 15 seconds apart. Disk numbers can change. FrostByte never assumes C: is disk 0. Volumes on the same disk share that disk's traffic, so don't sum those rows. Virtual storage may represent a virtual disk.

Rates show as unavailable on the first sample, after counter resets or long gaps, or when the mapping, permissions or counters are missing or ambiguous. Multi-extent volumes are unsupported. FrostByte doesn't change diskperf, enable counters, inspect files on the drives or run admin commands.

Optional sensor polling is **off by default**. Add `"driveHealth": true` at the top level of home.json to request Windows [temperature](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddstor/ns-ntddstor-_storage_temperature_data_descriptor) and [failure prediction](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddstor/ni-ntddstor-ioctl_storage_predict_failure) once per mapped disk every five minutes. Queries may wake a sleeping drive. These are the first sensor and a yes/no driver prediction, sometimes backed by SMART. Driver support and access vary. No prediction guarantees disk health. Unsupported readings stay unavailable. Raw SMART data never goes to the dashboard. A predicted failure raises an alert without initiating recovery.

## Configure checks

Keep existing services and add the desired entries under `services` in home.json. Restart FrostByte after editing. This example shows the complete shape. Choose ports and paths that correspond to your own local services.

```json
{
  "driveHealth": false,
  "services": {
    "Immich": {"kind": "immich", "port": 2283},
    "Jellyfin": {"kind": "jellyfin", "port": 8096},
    "Listener": {"kind": "tcp", "port": 9000},
    "Readiness": {
      "kind": "http", "port": 8080, "path": "/health",
      "status": 200, "contains": "service=ready", "maintenance": "23:45-00:15"
    },
    "Nightly job": {"kind": "heartbeat", "file": "nightly.json", "maxAgeSeconds": 90000}
  }
}
```

- **TCP** checks for a connection within three seconds. A listener may still have an unhealthy application behind it.
- **HTTP** sends a loopback GET with a three-second deadline. By default any 2xx or 3xx passes. Redirects aren't followed. Use `status` to require a specific code and `contains` for a case-sensitive literal UTF-8 match within the first 65,536 response bytes. Choose an unambiguous, non-secret marker. A substring such as `ready` also matches `not ready`. Response text stays out of history and the dashboard.
- **Heartbeat** reads a local file without opening an incoming port. An existing job should atomically replace `.data/status/nightly.json` after success with UTF-8 JSON such as `{"updated":1797000000}`, substituting the current Unix time in whole seconds. With `FROSTBYTE_DATA_DIR`, use its `status` subfolder. Create this private folder for the producer and restrict writes to trusted jobs. Use a simple JSON filename with letters, digits, underscores or hyphens. Files larger than 4 KiB, invalid or future timestamps, missing files and ages exceeding `maxAgeSeconds` fail. Heartbeats are observe-only. FrostByte doesn't schedule jobs or verify what they did.

Any service can have one daily `maintenance` window in server local time, including overnight. The start is inclusive and the end exclusive. Local daylight-saving changes apply. Scheduled checks are skipped and excluded from availability. An open incident keeps its previous action budget. Recovery is blocked and requires three new failures after the pause. Existing service-reported failures such as TLS errors still count as failed probes with recovery blocked.

Monitor shows current and last observed outage durations. Each interval from a failed sample to the next observation counts until the first pass. Skipped observations, restarts and gaps longer than 90 seconds add no time. Short failures can be missed between samples. Three consecutive failures still open an incident and two passes close it. The first pass ends the measured outage even while the incident awaits confirmation.

## Verify on Windows in an isolated checkout

1. Keep the normal account and default loopback binding. Use a disposable data directory, a test config with no container bindings, and no configured notification or AI credentials. Run `py -3 -m unittest discover -s tests -v`. Check whether the native Windows test passed or skipped.
2. Compare the rows with Disk Management or read-only PowerShell commands `Get-Volume` and `Get-Partition | Select-Object DriveLetter,DiskNumber`. After two samples, compare disk numbers and the direction of activity with Task Manager during ordinary use. The sample periods differ. Use the simulated missing-D: test instead of disconnecting a disk.
3. Check the no-sensor default first. If already authorised, try the opt-in setting. Leave unsupported counters unavailable and keep privileges unchanged.
4. Test against a disposable local listener and a test heartbeat. Change the expected marker or timestamp to simulate a failed check. Check the failure duration and two passing observations. Set a short window around the current time and confirm the check count stays flat. Verify the companion, themes, poke and isolated recovery demo.
5. For idle cost, close the browser and observe the Python process for several minutes in Task Manager. Compare the same config before and after enabling sensors. No measurements from the target Windows server are included here.

## Review evidence

The cloud Linux run used Python 3.12 with a temporary database, no browser, no external integrations and three local checks (TCP, HTTP content, heartbeat). Over 45 seconds after a two-second warmup, the server used 0.3% of one CPU core and averaged 21.43 MiB resident memory (21.35–21.50 MiB). All four observations of each check passed. The measurement used an external process sampler, which the application doesn't require. This short idle sample excludes Windows disk APIs, browser rendering, Docker and live home services.
