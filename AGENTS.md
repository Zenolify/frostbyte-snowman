# Working on Frostbyte

- Start from the README. Keep the live demo runnable with Python and no required external credentials.
- Use [the frontend handoff](docs/frontend-handoff.md) for the browser contract and [the sponsor setup](docs/sponsor-setup.md) for deployment.
- Keep the public pages limited to aggregate vitals, pet interactions, diary notes, report results and redacted recovery events. The demo sends fixed simulated CPU readings to an isolated server-side queue.
- Recovery pauses Frostbyte's optional diary jobs. Keep its state transitions visible and independent of system administration.
- Serve only `public/`; keep the diary, configuration and model credentials on the server.
- Frostbyte makes recovery decisions on the VM. Trigger.dev receives aggregate results after recovery and writes a recap.
- Storage recovery can only delete expired report files under the dedicated report cache.
- The AI responder may only choose from `ACTIONS` in `responder.py`, and `Pet.run_action` is the only code that carries them out. Add an action in both places or not at all. Never run model output as a command.
- Run `python3 -m unittest discover -s tests` and test the poke and recovery flows before merging.
