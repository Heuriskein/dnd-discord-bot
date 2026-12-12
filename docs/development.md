# Development

Back to the [README](../README.md).

## Running the tests

The date and time parser (`timeparse.py`), whisper delivery and dice rolls (`dice.py` and `/roll`) have unit tests in `tests/`. They use Python's built-in `unittest`, so nothing extra needs installing. From the bot's folder:

```powershell
.venv\Scripts\python -m unittest -v
```

The tests use a fixed "now" (Saturday 2026-12-12, 10:00 Los Angeles time), so they give the same result whenever they run. They don't touch Discord or the running service, so they're safe to run while the service is up.

Run them after any change to `timeparse.py`, and add a case for any new time format. The dice tests fix what each die rolls by patching `random`, so they're predictable too.

## Trying a change in the real bot

Stop the service first, then run the bot by hand so you can see its log in the terminal:

```powershell
Stop-Service gmbot
.venv\Scripts\python bot.py
```

Press Ctrl+C to stop it, then run `Start-Service gmbot`. Never run both at once, or every scheduled message is sent twice.

## Planned features

See [ideas.md](../ideas.md) for the index of planned features and their full plans.
