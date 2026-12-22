# Demo script for judges

Frostbyte is a server health dashboard where a pixel-art snowman shows how a real VM is doing. When the VM overloads, Frostbyte pauses its optional work, asks a model what to do, and sends a recap through a Trigger.dev background task.

## Before you present

1. On the exe.dev VM, pull the branch and start the server with the model and Trigger variables set:

   ```bash
   export FROSTBYTE_LLM_BASE_URL=... FROSTBYTE_LLM_MODEL=...   # AI diary and AI responder
   export TRIGGER_SECRET_KEY=...                                # cloud recap
   python3 server.py --host 0.0.0.0 --port 8000 --note-interval 10
   ```

2. Open `/developer/` on your laptop and check the panels:
   - The **AI responder** row in **Live server** should say `On`.
   - **Cloud recap** should say `Waiting for an incident`. `Not configured` means the Trigger key is missing.
3. Press **Burn real CPU (10s)** once as a rehearsal. Within about 15 seconds the timeline should show the burn, the diary pausing, `AI chose stop_burn` and the diary resuming. A cloud recap appears a few seconds later. Wait 30 seconds before the real run, because of the burn cooldown.
4. Open the main page on your phone and confirm it loads over the public HTTPS address.

If the model is down on the day, the demo still works: the thresholds pause and resume the diary, the timeline says `AI responder unavailable`, and the recap uses the built-in text.

## The 60-second story

1. **Healthy (10s).** Phone: the snowman is cozy and the vitals are real. "Everything on screen is read from the VM."
2. **Overload (15s).** Laptop dashboard: press **Burn real CPU**. CPU climbs to 100% and the history chart spikes. "That is real load on this machine, not a mock."
3. **Recovery (15s).** The timeline shows `Diary work paused`, then `AI chose stop_burn` with the model's reason, then `Diary work resumed`. "Frostbyte pauses its own optional work on fixed thresholds. The model then looks at the busiest processes and picks from four allowed actions."
4. **Recap (10s).** The **Cloud recap** panel completes and shows who wrote it. "Trigger.dev runs the recap in the background. The VM keeps recovering whether or not the cloud is reachable."
5. **Backup (optional).** **Simulate an overload** runs the same recovery policy on a fixed CPU trace, in case the VM is quiet or the burn cooldown is active.

## Be straight about the limits

- The model chooses from a fixed list: stop the burn, hold the diary, purge expired cached reports, or do nothing. It cannot run commands.
- The thresholds already handle CPU recovery. The model adds a reasoned decision and an explanation on top. It is not the only safety net.
- Disk recovery can only delete expired cached reports. Say so if asked.
- The burn is a controlled load that Frostbyte starts itself, so the model is fixing a problem the demo creates.

## If something goes wrong

| Symptom | Likely cause |
| --- | --- |
| Burn button says `Cooling down` | The 30 second cooldown. Wait, or use the simulation. |
| Timeline never shows `AI chose …` | The model variables are not set, or the responder's 30 second cooldown has not passed. |
| `AI responder unavailable` | The endpoint failed or the model did not return JSON. Try a stronger model. |
| Cloud recap stays `Not configured` | `TRIGGER_SECRET_KEY` is not set on the VM. |
| Cloud recap says `Unconfirmed` | The run took over 45 seconds. Check it in the Trigger.dev dashboard using the run ID. |
| Recap says `Built-in text` | `LLM_API_KEY` and `LLM_MODEL` are not set in the Trigger.dev environment, or the endpoint is not public. |
