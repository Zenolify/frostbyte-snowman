# Read-only FrostByte MCP

## What runs locally

The dashboard works without MCP or credentials. The optional component uses the [official Python SDK](https://github.com/modelcontextprotocol/python-sdk) and a separate loopback process. A compatible local client must support Streamable HTTP and a custom Authorization header. The only tool is **get_health**. Its argument object is `{}`.

When explicitly enabled, the monitor atomically replaces one small `mcp-health.json` under its private data directory each monitoring round (normally about 15 seconds). The MCP process reads this fixed summary on demand. The cache is limited to 64 KiB and 256 services. If the export exceeds a limit or a write fails, the previous sample expires normally. The MCP process doesn't poll the dashboard, probe services, invoke Docker, read the database or use an LLM. Calling the tool more often won't make the readings newer. Keep the data directory outside `public/` and off shared drives. Restrict access to trusted OS accounts. For stronger isolation, run the reader with read-only access to the summary and no Docker, server or model credentials.

| Field | Interpretation |
| --- | --- |
| `state`, `sampledAt` | `ok` means the sample is available, even if a service is down. Timestamp in Unix seconds. Missing, invalid or stale samples withhold readings. Samples over 90 seconds old are stale. |
| `cpuPercent`, `memoryPercent`, `memoryTotal`, `uptimeSeconds` | CPU and memory use, physical RAM in bytes, host uptime in seconds. Unsupported readings are null. |
| `diskTotal`, `diskFree`, `drives` | Data-volume bytes and, on Windows, C: and D: capacity plus mapped physical disk number and read/write bytes per second. Rates need two samples. Shared disks report the same traffic. [Mapping limitations](monitoring.md) apply. |
| `services` | One-based IDs in configuration order, an allowlisted integration kind, check result, maintenance flag, latency in ms and current/last observed outage seconds. IDs can change after a configuration edit. Null status during scheduled maintenance means no observation. |
| `backup`, `sync` | Reserved, always null in this version. No Kopia or Syncthing collector is included. Never infer a successful backup or sync from a heartbeat. |

No service labels, addresses, paths, request bodies, notes, log text, prompts, player information, device identifiers such as serial numbers, or credentials are exported. Even aggregate health can reveal usage patterns. Only use a trusted client. A cloud-backed assistant may send tool results to its provider. The tool offers no file selector, shell, recovery, restart, device control or write operation.

## Opt in on a test machine

These instructions are for a future, approved local setup. They do not change Windows startup, routing, firewall settings or your live server.

1. Use a private checkout and a test `home.json`. Set the top-level boolean `"exportMcpHealth": true` alongside `"services"`. For a host-only trial use `{"services": {}, "exportMcpHealth": true}`. Don't replace an existing services list. Start the dashboard normally and wait for one sample.
2. Use a separate Python environment for the reader. If the optional packages are not available, the installation command after approval in that environment is `python -m pip install -r requirements-mcp.txt`. There is no auto-install. Use the same private `FROSTBYTE_DATA_DIR` in both processes if you override the default.
3. Generate a fresh random token in a password manager, for example 64 random hex characters. Use a unique test token for Inspector. Keep it out of command arguments, URLs, configuration files, screenshots and chat. From the checkout in a second PowerShell terminal with the reader environment active, enter it at the private prompt.

```powershell
$secret = Read-Host "Temporary FrostByte MCP token" -AsSecureString
try {
    $env:FROSTBYTE_MCP_TOKEN = [System.Net.NetworkCredential]::new("", $secret).Password
    python mcp_server.py
} finally {
    Remove-Item Env:FROSTBYTE_MCP_TOKEN -ErrorAction SilentlyContinue
    $secret.Dispose()
}
```

4. Connect only to `http://127.0.0.1:8765/mcp`. Authentication is required even locally. Supply `Authorization` with value `Bearer <token>` through your client's secret handling. Keep the URL free of query parameters. A wrong or absent token should give HTTP 401. Unexpected host, browser origin and forwarding headers are rejected. This stateless server accepts MCP POSTs up to 16 KiB. An authenticated GET returns 405 because there is no persistent event stream. Do not put this endpoint behind a public proxy, open a port or send its token over plaintext LAN HTTP.
5. To revoke access, stop the reader with Ctrl+C. Use a new token on the next start. To stop exports, turn `exportMcpHealth` off and restart the dashboard. The last file may remain on disk. An already-running reader can use it for up to 90 seconds after its timestamp.

## Verify with MCP Inspector

Use an already approved [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector) on the same computer. Launch the installed `mcp-inspector` web client on loopback with its normal local authentication intact. Keep its launch URL private. In the server settings choose Streamable HTTP, the URL above, and a custom Authorization header. If the version offers protocol eras, use legacy for the SDK's 2025-11-25 protocol. Use Inspector's local backend for the request. Don't disable origin checks for a direct browser connection.

**Use a disposable token.** [Inspector server settings](https://modelcontextprotocol.io/docs/tools/inspector/web) may persist custom headers in the catalog as entered. Use a private test catalog. Remove the entry when finished, close Inspector, stop the reader and discard that token.

- First try without the header and check for denial. Then connect with the test token, list tools and run `get_health` with no arguments. Expect exactly one tool, no resources and no prompts.
- Compare the sample with Monitor. Check that no service label or sensitive detail appears. Stop the disposable dashboard, leave the reader running, and verify that after 90 seconds results become stale.
- Run `python -m unittest discover -s tests -v` in the reader environment for the automated checks. Without the optional packages the transport tests skip. SDK client tests and manual Inspector verification are separate.

## ChatGPT and private tunnels are a separate, untested option

This local server has **no direct ChatGPT connection**. OpenAI's [authentication guide](https://developers.openai.com/plugins/build/auth) describes OAuth 2.1 for authenticated plugins and says ChatGPT cannot present custom API keys. The local static bearer token is for compatible clients. A tunnel alone doesn't add OAuth or resolve Host and Origin requirements. An authenticated integration would need a separately reviewed compatible OAuth design. Never remove local authentication to make a connection succeed.

Only consider the following if the intended account and workspace allow it and a compatible authentication design is in place.

- Check [custom MCP server permissions](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) in the intended ChatGPT workspace. The current web flow starts in **Plugins → + → Add custom MCP server**. It has a per-server risk review. The permission is **Create plugins with MCPs**. Business limits creation to admins and owners. Enterprise/Edu can delegate creation to selected members via roles. Access to an existing plugin such as Moodle doesn't establish permission to create one.
- Follow the [Secure MCP Tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) for the intended Platform organization. Creating or editing requires **Tunnels Read + Manage**. Running the outbound client and selecting the tunnel require **Tunnels Read + Use**. Associate the owning Platform organization and the specific ChatGPT workspace. Include any separate Platform organization used for Codex or API calls. For personal accounts use that account's own Platform organization. A personal organization alone does not confer workspace access.
- The private connection choice in Plugins is **Tunnel**. Only an authorized operator should consider a tunnel client with a restricted runtime key on a host able to reach the reader. Keep the dashboard out of the tunnel. The runtime key and local bearer serve different purposes. WARP or VPN routing on a user's device gives a cloud assistant no automatic route to loopback.

No account permissions, identity provider, tunnel, plugin, Cloudflare setting or remote connection have been configured or verified here.

## Verification and limits

On a disposable Linux checkout with Python 3.12 and MCP SDK 1.29.0, the real SDK client negotiated Streamable HTTP and exercised the tool over loopback. The tests cover authentication, missing and stale data, schema validation, rejection of extra arguments, service-name privacy and the absence of control tools. The SDK emitted a Pydantic settings warning about the lifespan annotation. Initialization and shutdown succeeded.

A separate process test exercised the dashboard poke route, verified that the reader refused to start without its token and confirmed that a later tool call saw a newer sample. Across three idle intervals (32, 45 and 25 seconds), the reader used about 48.1 MiB resident memory and 1.1–3.7% of one CPU core. The dashboard used about 21.3 MiB and 0.2–2.0% of one core. No services were configured, the browser was closed and no tool calls ran during measurement. These short cloud measurements may differ substantially on Windows.

For Windows verification, use a test checkout with no container bindings. Run the suite first with the standard library and again with the optional SDK in an approved environment. Check the skip counts. The native round-trip test compares actual disk and host samples with the cached values. The SDK transport tests require the optional dependencies. Compare C: and D: in Monitor with the tool after two samples and follow the [disk verification steps](monitoring.md). Check denial without a token and stale data after stopping the dashboard. Exit both processes and confirm the reader has stopped. Physical hardware, manual Inspector use and cloud account connectivity require separate verification.
