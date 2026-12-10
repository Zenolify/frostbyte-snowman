# Working on Frostbyte

- Start from the README. Keep the live demo runnable with Python and no required external credentials.
- Keep the public page limited to aggregate vitals, pet interactions and diary notes. The demo button uses a labelled client-side simulation.
- Recovery pauses Frostbyte's optional diary jobs. Keep its state transitions visible and independent of system administration.
- Serve only `public/`; keep the diary, configuration and model credentials on the server.
- Run `python3 -m unittest discover -s tests` and test the poke and recovery flows before merging.
