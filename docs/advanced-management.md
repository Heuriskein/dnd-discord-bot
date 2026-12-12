# Advanced management

Back to the [README](../README.md).

## Who can use the bot

The bot has no built-in idea of "the GM". It lets anyone who passes two checks use it. The exceptions are `/roll` and `/check`, which everyone can use: see [`/roll` and `/check` are for everyone](#roll-and-check-are-for-everyone).

### 1. The Manage Server permission (always on)

Every command except `/roll` and `/check` is registered with Discord as needing **Manage Server**. Discord hides the commands from everyone else, so the bot never even sees their attempts.

A server admin can change who sees the commands, by role, user or channel, under **Server Settings → Integrations → your bot**.

Without `ALLOWED_USER_IDS`, **everyone with Manage Server counts as the GM.** That includes co-admins and moderators. They all share one queue: `/schedule list` shows every scheduled message, whoever created it, and any of them can edit or cancel it.

### 2. `ALLOWED_USER_IDS` (optional)

For a strict list, put Discord user IDs in `.env`. The bot then rejects commands from anyone else, even people with Manage Server.

1. **Find your user ID.** In Discord, go to Settings → Advanced and turn on **Developer Mode**. Then right-click your name, in a member list or on one of your messages, and choose **Copy User ID**.
2. **Edit `.env`** in the bot's folder:
   ```
   ALLOWED_USER_IDS=123456789012345678
   ```
   For several people, separate the IDs with commas: `ALLOWED_USER_IDS=111111111111111111,222222222222222222`.
3. **Restart the service** from an admin PowerShell so it reads the change:
   ```powershell
   Restart-Service gmbot
   ```

Both checks apply. A user needs to see the command, through Manage Server or an Integrations override, **and** be on the list. To check it worked, ask someone who isn't on the list to try a command. They should get "You don't have permission to use this command." or not see the command at all.

Leave `ALLOWED_USER_IDS` empty to go back to "anyone with Manage Server".

### `/roll` and `/check` are for everyone

`/roll` and `/check` are registered with no required permission, and `ALLOWED_USER_IDS` doesn't block them (they're in `PLAYER_COMMANDS` in `bot.py`). For `/check`, only the GM can pick a `player` to roll for. The same two checks decide **who counts as the GM** for these two commands. The GM's rolls are secret by default, they can pick a `channel`, and the bot posts their public rolls as itself. Everyone else gets public-by-default rolls, posted as a reply to their command, in the channel they typed it in.

If an Integrations override limits the whole bot (not one command) to certain roles, `/roll` and `/check` are limited too. To open them up, go to **Server Settings → Integrations → your bot**, pick each one, and allow @everyone.

### Who gets the bot's DMs

Each scheduled message remembers who created it. If the message is missed or fails to send, the bot DMs that person. Nobody else is notified.
