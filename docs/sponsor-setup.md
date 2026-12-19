# Legacy hackathon integrations

The home version binds to loopback and rejects public proxy requests. Do not put this dashboard behind a public proxy. The original VM demonstration is preserved in [the hackathon revision](https://github.com/Zenolify/frostbyte-snowman/tree/cbd4338ddc0bb140500142fa9718978ddbf6faa4). No cloud account is required for home monitoring.

For an existing Trigger.dev project, the optional recap worker uses TRIGGER_SECRET_KEY in the server environment. Setting FROSTBYTE_TRIGGER_DEMO=1 opts the first simulated recovery into that recap too. Leave both unset for local-only operation. The worker has no role in service control.
