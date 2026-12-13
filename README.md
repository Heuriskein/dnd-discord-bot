# GM Discord bot

A helper for running a D&D game on Discord. It posts your messages as the bot, now or at a time you pick, with no prefix and no "scheduled by" line. It sends players secret notes, runs private side threads, rolls dice, and rolls skill checks using each player's D&D Beyond character.

## Commands

| Command | What it does |
|---|---|
| `/say [channel] [attachment]` | Opens a box for your message and posts it right away. |
| `/whisper <player> [attachment]` | A secret note to one player. Leave **When** blank to send it now, or fill it in to schedule it. See [Whispers](#whispers). |
| `/schedule new [channel] [attachment]` | Opens a box for the time and the message. |
| `/schedule list` | Lists what's waiting to be sent. Only you see the list. |
| `/schedule edit <number> [channel] [attachment]` | Change the time, text or channel, or replace the file. |
| `/schedule cancel <number>` | Deletes the message without sending it. |
| `/thread new <name> <player> [channel]` | Makes a private thread for a player and you, e.g. "Thorin's dreams". See [Private threads](#private-threads). |
| `/thread add <player> [thread]` / `/thread remove <player> [thread]` | Adds a player to a private thread, or takes them out. |
| `/thread close [thread]` / `/thread reopen <thread>` | Closes a thread (archived and locked, kept for the record), or opens it again. |
| `/thread list` | Your private threads and who is in each. |
| `/roll <dice> [label] [secret] [channel]` | Rolls dice. **Players can use it too.** Rolls are public unless you add `secret:True`. See [Rolling dice](#rolling-dice). |
| `/check <skill> [player] [character] [roll] [secret] [everyone] [player2-4] [character2-4]` | Rolls a skill, ability check or save with a character's modifier. **Players can use it too.** Public unless you add `secret:True`, as with `/roll`. You can roll for players or characters, several at once, the whole party, or everyone in the thread you're in. See [Checks](#checks). |
| `/character link <player> <url>` | Links a player to their D&D Beyond character and shows you the modifiers it works out. See [Characters](#characters). |
| `/character list` | Every character in the server and the player it's linked to. Flags a character linked to more than one player. |
| `/character show <player>` | Shows a player's modifiers. |
| `/character set <player> <stat> <value>` | Sets one modifier by hand, e.g. `perception +7`. It wins over D&D Beyond. `clear` removes it. |
| `/character refresh [player]` | Reads characters from D&D Beyond again, e.g. after a level-up. Without a player, everyone. |
| `/character unlink <player>` | Forgets a player's character. |

If you leave out the channel, the message goes to the channel you typed the command in. Confirmations such as "Posted", "Scheduled" and "Cancelled" come to you by DM, so the channel stays clear. Problems, and `/schedule list`, appear in the channel as replies only you can see. If your DMs are closed, confirmations appear that way too. The text box keeps line breaks, Markdown, `@everyone`, role mentions and emoji, up to 2000 characters.

You can write the time like this: `fri 7pm`, `friday at 19:00`, `tomorrow 18:30`, `tonight 9pm`, `7pm` (the next 7pm), `12/14 7:30pm`, `dec 14 7pm`, `2026-12-14 19:30`, `in 2h 30m` or `+90m`. Times use the `TIMEZONE` from `.env`. After you schedule, the bot replies with a Discord timestamp, which shows in your own local time so you can check it.

## Whispers

`/whisper` sends one player a note that nobody else can see, or even tell exists.

- **Each player gets a private notes thread,** named like "GM Notes - Thorin". Only that player, you and the bot are in it. The first whisper creates it and @mentions the player. Every later whisper to them goes into the same thread, exactly as you wrote it, with nothing added. Creating a private thread leaves nothing in the channel, so other players see no trace.
- **Players reply in their thread,** so the whole exchange stays together and you never get a reply without its context. Answer by typing there yourself, or with `/whisper` if you want the reply to come from the bot.
- **Where the threads live:** set `NOTES_CHANNEL_ID` in `.env` to a channel every player can see, for example #notes. If it isn't set, a player's thread is made in the channel where you first whisper to them. (Anyone with **Manage Threads** can see every private thread, so don't give players that permission.)
- **Notifications:** after the first note, whether a new note notifies someone depends on their notification settings for the thread. Ask players to set their notes thread to **All Messages** (right-click the thread → Notification Settings), and do the same for yourself on each player's thread.
- **Afterwards** the bot DMs you a link to the note, like every other confirmation.
- **A record for you:** set `GM_LOG_CHANNEL_ID` in `.env` to a private channel only you can see, and every whisper is copied there. Get the ID by right-clicking the channel → Copy Channel ID, with Developer Mode on. Restart the service after changing `.env`.
- Scheduled whispers show up in `/schedule list` with 🤫. `edit` and `cancel` work on them as on any scheduled message.

Notes are up to 2000 characters, plus one optional file.

## Private threads

A private thread is a lasting side channel for one player, or a few, plus you: *"Thorin's dreams"*, *"The rogues' guild"*. Only the people in it can see it, and you're always in it.

- **`/thread new name:Thorin's dreams player:@Thorin`** makes the thread under the channel you're in (or pick a `channel`) and adds you and the player. The bot's first message @mentions them, so they notice. Players can't add anyone else.
- **`/thread add player:@Mira`** and **`/thread remove player:@Mira`** change who's in it. Type them inside the thread, or pick the thread with `thread`. An added player gets an @mention. A removed player can't see the thread any more.
- **`/thread close`** posts *"🔒 The GM closed this thread."*, then archives and locks it. It's kept, and only you can post in it. **`/thread reopen`** opens it again.
- **`/thread list`** shows your private threads, whether each is open or closed, and who is in it. Only you see it.

`/say` and `/schedule` can post into a private thread: pick it as the `channel`. A thread nobody has written in for a week archives itself (it's hidden but not lost). A scheduled message reopens it before posting.

**Setup:** `/thread list` needs Discord to tell the bot who's in each thread. In the [Developer Portal](https://discord.com/developers/applications), open your application → **Bot**, turn on **Server Members Intent** under Privileged Gateway Intents, and save. If the list still shows only the bot, run `Restart-Service gmbot`. Without the switch, the list shows only the bot, and says so. Everything else works without it.

**Who else can see private threads:** anyone with **Manage Threads** in that channel. Don't give players that permission. A player can only be in a thread under a channel they can see.

`/whisper` uses the same kind of thread: each player gets one notes thread, managed by the bot. `/thread` is for everything else.

## Rolling dice

**Everyone can use `/roll`**, players included. It and `/check` are the only commands they see.

`/roll 1d20+5` rolls with each die shown: *🎲 1d20 (14) + 5 = **19***. Add a `label` to say what it's for: *🎲 **Stealth**: 1d20 (14) + 5 = **19***. A label never pings anyone, even if it contains `@everyone`.

**Rolls are public by default, yours included.** Add `secret:True` to roll so that only you see it, and nothing is posted. To add `secret`, press Tab after the dice (or click after them), pick **secret** and choose True.

| | Public rolls |
|---|---|
| **You (the GM)** | Posted in the channel as the bot |
| **Players** | Posted as a reply to their command, so Discord shows "Thorin used /roll" above it |

Players' rolls always show who rolled, so a player can't make a message that looks like it came from you. They don't need the bot to have permission to post in the channel either.

- **Dice:** `1d20+5`, `8d6`, `2d20kh1+3` (advantage: keep the highest), `2d20kl1` (disadvantage: keep the lowest), `4d6kh3`, `1d8+1d6+3`. A 20 or a 1 on a die is shown in bold, and dice that were dropped are crossed out. Up to 1000 dice in one roll.
- **`channel`** (GM only): post the roll somewhere else. The bot then DMs you the roll too, since you won't see it where you are. If you pick a channel and also set `secret:True`, nothing is posted, and the reply says so. Players' rolls always go in the channel they type in.

## Checks

`/check Perception` rolls a d20 with the character's modifier, so nobody has to look it up: *🎲 **Darret** · Perception: 1d20 (12) + 4 = **16**.* It works for every skill, ability check and saving throw, and for Initiative. Start typing to pick one.

**Everyone can use it.** Players roll for their own character, which you link first: see [Characters](#characters). You can roll for any player with `player:@Nora`, or pick their character by name with `character:Nina Wildbranch` (start typing to choose from the list; a name typed by hand must be the whole name).

- **`secret`** works exactly as in `/roll`: checks are public unless you add `secret:True`. Players' public checks are a reply to their command, so Discord shows who rolled. Yours are posted as the bot.
- **`roll`:** advantage or disadvantage. Both dice are shown, with the dropped one crossed out.
- **`everyone:Whole party`** (GM only) rolls every linked character at once and lists them highest first. It's for "does anyone notice?":

  > 🎲 **Nina Wildbranch** · Perception: 1d20 (18) + 3 = **21**
  > 🎲 **Finian Goodbarrel** · Perception: 1d20 (11) + 3 = **14**
  > 🎲 **Nixy Thrumdazzle** · Perception: 1d20 (9) + 1 = **10**

  There's no header, so it reads like separate rolls. Like your other checks, it's public unless you set `secret:True`. A character linked to two players is rolled once. Players with no character, or no value for that skill, are left out.
- **`everyone:Everyone here`** (GM only) does the same, but only for the characters of the people where you typed the command. In a thread, that's the people in the thread, so it's the way to roll for everyone in a `/thread`. In a channel, it's everyone who can see the channel.
- **`player2`–`player4`** and **`character2`–`character4`** (GM only) roll several at once, listed the same way. Mix them freely, e.g. `player:@Nora character:Finian Goodbarrel`. Someone named twice is rolled once.

A natural 20 or 1 shows in bold. The roll uses the character's current value, including anything set by hand.

Checks with a DC and text that depends on the result (*"on a success, post this"*) are planned as part of [scenes](ideas/scenes.md).

## Characters

The bot keeps each player's modifiers (ability checks, saves, skills and initiative) so that `/check` can use them. Only you can use `/character`, and its replies are visible only to you.

**Link each player once:** `/character link player:@Thorin url:https://www.dndbeyond.com/characters/12345678`. Copy the link from the character's page on D&D Beyond. The bot reads the sheet and shows you a table of what it worked out: P marks proficiency, E expertise, ½ half proficiency (Jack of All Trades). **Check it against the sheet.** It adds up race, class, background, feats and equipped (and attuned) magic items. Unusual features may come out wrong, and it doesn't read manual adjustments made on D&D Beyond (it warns you if the sheet has any).

**Fix anything wrong by hand:** `/character set player:@Thorin stat:Perception value:+7`. A value set by hand is marked ✱ and always wins, even after a refresh. `value:clear` goes back to D&D Beyond's number. You can also skip D&D Beyond entirely and set every value by hand.

**To see who has which character,** run `/character list`. It also warns if one D&D Beyond character is linked to more than one player, so you can `/character unlink` the wrong one.

**After a level-up,** run `/character refresh`. Without a player it refreshes everyone, and tells you what changed. Values set by hand are kept. Linking a player to a *different* character clears them.

### Which characters the bot can read

D&D Beyond has no official way for other programs to read characters. The bot uses the same unofficial address D&D Beyond's own site uses. It could stop working if D&D Beyond changes its site. If that happens, values set by hand still work.

- **Public characters** work with no setup. On D&D Beyond: open the character → **Home → Character Settings → Character Privacy → Public**.
- **Characters in your campaign, without making them Public:** give the bot your D&D Beyond login cookie. Then it reads characters as you, so anything you can see as the campaign's DM works, including **Campaign Only** characters.
  1. Log in to dndbeyond.com in your browser.
  2. Press F12. In Chrome or Edge, go to **Application → Cookies → https://www.dndbeyond.com**. In Firefox, go to **Storage → Cookies**.
  3. Find **CobaltSession** and copy its Value.
  4. In `.env`, set `DDB_COBALT_SESSION=` to it, then run `Restart-Service gmbot` from an admin PowerShell.

  **This cookie is your whole D&D Beyond login**, not a limited key: anyone who has it is logged in as you. Keep `.env` private, as you already do for the bot token, and never paste it into Discord or a chat.

  The cookie is in the browser's developer tools because it's marked HttpOnly: typing `document.cookie` in the console won't show it.

#### When the cookie expires

The cookie stops working when you log out of D&D Beyond, and after a while even if you don't. `/character link` and `/character refresh` then answer *"D&D Beyond didn't accept DDB_COBALT_SESSION in .env. It has probably expired…"*.

**Only those two commands need it.** Everything else uses the values the bot already saved, including rolls and checks, so an expired cookie never stops a game. Players keep the values from their last refresh until you renew it.

To renew it:
1. Log in to dndbeyond.com again if you were logged out.
2. Copy **CobaltSession** again, the same way as above (F12 → Application or Storage → Cookies → https://www.dndbeyond.com).
3. Replace the old value after `DDB_COBALT_SESSION=` in `.env` and save.
4. Run `Restart-Service gmbot` from an admin PowerShell. The bot reads `.env` only when it starts.
5. Run `/character refresh` to check it works.

## Who can use it

Only people with **Manage Server** permission can see the commands, except `/roll` and `/check`, which everyone can use. You can change that under Server Settings → Integrations → your bot. To limit it to specific people, such as just you, see [Who can use the bot](docs/advanced-management.md#who-can-use-the-bot).

## One-time setup

1. Go to https://discord.com/developers/applications and choose **New Application**. Give it the name players should see.
2. Under **Bot**, click **Reset Token**, then copy the token. You can also set the avatar here. On the same page, under Privileged Gateway Intents, turn on **Server Members Intent** and save: `/thread list` needs it to see who's in each thread.
3. Under **OAuth2 → URL Generator**, tick the scopes `bot` and `applications.commands`. Then tick these bot permissions: View Channels, Send Messages, Send Messages in Threads, Create Private Threads, Manage Threads, Embed Links, Attach Files, Read Message History, Mention Everyone. (The thread permissions are for whispers and private threads. If the bot is already in your server, see [Adding permissions later](#adding-permissions-later).) Open the URL it generates and add the bot to your server.
4. Double-click `install-service.bat` and accept the admin prompt. The first time, it opens `.env` in Notepad. Paste the token, and set `GUILD_ID` to your server's ID: turn on Developer Mode, right-click the server icon and choose Copy Server ID. Check `TIMEZONE` too. Save the file.
5. Double-click `install-service.bat` again. It installs everything and starts the service, which takes a minute or two the first time:
   - an all-users Python 3.12, through winget. Services can't use the Microsoft Store Python.
   - the bot's packages, in `.venv`
   - [WinSW](https://github.com/winsw/winsw), the wrapper that runs it as a service

   It finishes with "Service 'gmbot' is Running". The commands are then ready in your server.

### Adding permissions later

If you added the bot before a feature needed a new permission, run:

```powershell
.venv\Scripts\python invite_link.py
```

It opens an invite link in your browser, with every permission the bot needs already set, and copies the link to your clipboard too. The list is in `invite_link.py`. Open the link and click **Authorize**. Discord updates the bot's role in place, so the bot doesn't leave the server and nothing else changes. Don't build the link by hand in the URL Generator: it starts blank, and the bot's role gets exactly what's ticked, so anything you forget is removed.

Or go to Server Settings → Roles → the bot's role and turn on just the missing permissions. That can't remove anything.

Private channels also need the bot allowed in that channel's own permissions.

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
- If it's more than 30 minutes late, it isn't posted. The bot DMs you, and `/schedule list` marks the message as missed. Give it a new time with `/schedule edit`, which also re-arms it, or delete it with `/schedule cancel`.

Change the cutoff with `MAX_LATE_MINUTES` in `.env`. Set it to `0` to always post, however late. Everything the bot keeps is in `data\`, so restarts are safe: pending messages in `schedule.json` and their files in `files\`, each player's whisper thread in `note-threads.json`, private threads in `threads.json`, and characters in `characters.json`. (`checks.json` is for checks in scenes, which are planned.)

If a message can't be sent, for example because its channel was deleted or the bot lost permission, the bot DMs you. The message stays in `/schedule list` with a warning. Fix the problem, then use `/schedule edit` to send it again.

To run it all the time without your PC, any small always-on host that runs Python works, such as a Raspberry Pi or a cheap VPS. Copy the folder over, including `.env` and `data\`.

## Development

For running the tests and trying changes, see [docs/development.md](docs/development.md).
