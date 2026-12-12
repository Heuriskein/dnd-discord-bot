# GM Discord bot

Posts messages as the bot, either right away or at a time you pick. Players see only your text: there's no prefix and no "scheduled by" line.

## Commands

| Command | What it does |
|---|---|
| `/say [channel] [attachment]` | Opens a box for your message and posts it right away. |
| `/schedule [channel] [attachment]` | Opens a box for the time and the message. |
| `/scheduled list` | Lists what's waiting to be sent. Only you see the list. |
| `/scheduled edit <number> [channel] [attachment]` | Change the time, text or channel, or replace the file. |
| `/scheduled cancel <number>` | Deletes the message without sending it. |

If you leave out the channel, the message goes to the channel you typed the command in. The text box keeps line breaks, Markdown, `@everyone`, role mentions and emoji, up to 2000 characters.

You can write the time like this: `fri 7pm`, `friday at 19:00`, `tomorrow 18:30`, `tonight 9pm`, `7pm` (the next 7pm), `12/14 7:30pm`, `dec 14 7pm`, `2026-12-14 19:30`, `in 2h 30m` or `+90m`. Times use the `TIMEZONE` from `.env`. After you schedule, the bot replies with a Discord timestamp, which shows in your own local time so you can check it.

Only people with **Manage Server** permission can see the commands. You can change that under Server Settings → Integrations → your bot. To limit it to specific people, such as just you, see [Who can use the bot](docs/advanced-management.md#who-can-use-the-bot).

## One-time setup

1. Go to https://discord.com/developers/applications and choose **New Application**. Give it the name players should see.
2. Under **Bot**, click **Reset Token**, then copy the token. You can also set the avatar here.
3. Under **OAuth2 → URL Generator**, tick the scopes `bot` and `applications.commands`. Then tick these bot permissions: View Channels, Send Messages, Send Messages in Threads, Embed Links, Attach Files, Mention Everyone. Open the URL it generates and add the bot to your server.
4. Double-click `install-service.bat` and accept the admin prompt. The first time, it opens `.env` in Notepad. Paste the token, and set `GUILD_ID` to your server's ID: turn on Developer Mode, right-click the server icon and choose Copy Server ID. Check `TIMEZONE` too. Save the file.
5. Double-click `install-service.bat` again. It installs everything and starts the service, which takes a minute or two the first time:
   - an all-users Python 3.12, through winget. Services can't use the Microsoft Store Python.
   - the bot's packages, in `.venv`
   - [WinSW](https://github.com/winsw/winsw), the wrapper that runs it as a service

   It finishes with "Service 'gmbot' is Running". The commands are then ready in your server.

## Running as a Windows service

The bot runs as the Windows service **GM Discord Bot** (`gmbot`). It starts by itself when Windows boots, even if nobody logs in. If it crashes or can't reach Discord, it restarts. Manage it from the Services app (`services.msc`), or from an admin PowerShell:

```powershell
Restart-Service gmbot    # after editing .env or bot.py
Stop-Service gmbot
Start-Service gmbot
```

- **Logs:** look in `logs\`. `gmbot-service.err.log` has the bot's own log, such as "Logged in as …", sent messages and errors.
- **Running it by hand for debugging:** stop the service first, then run `.venv\Scripts\python bot.py`. Never run both at once, or every scheduled message is sent twice.
- **Removing it:** run `uninstall-service.bat`. Your `.env` and scheduled messages stay.
- **Account:** the service runs as LocalSystem, so it can read the project folder in your user profile. That's an all-powerful account, so keep the folder writable only by you.

The bot sends scheduled messages only while the PC is on and awake. If it was off or asleep at the scheduled time, it handles the message when it comes back:
- If it's up to 30 minutes late, the message is posted right away.
- If it's more than 30 minutes late, it isn't posted. The bot DMs you, and `/scheduled list` marks the message as missed. Give it a new time with `/scheduled edit`, which also re-arms it, or delete it with `/scheduled cancel`.

Change the cutoff with `MAX_LATE_MINUTES` in `.env`. Set it to `0` to always post, however late. Pending messages are saved in `data\schedule.json`, and attached files in `data\files\`, so restarts are safe.

If a message can't be sent, for example because its channel was deleted or the bot lost permission, the bot DMs you. The message stays in `/scheduled list` with a warning. Fix the problem, then use `/scheduled edit` to send it again.

To run it all the time without your PC, any small always-on host that runs Python works, such as a Raspberry Pi or a cheap VPS. Copy the folder over, including `.env` and `data\`.

## Development

For running the tests and trying changes, see [docs/development.md](docs/development.md).
