# Private threads

**Status:** **built.** Back to the [ideas index](../ideas.md).

## As built

All six commands, as planned below, in `bot.py` (`PrivateThreads`, the `/thread` group), tested in `tests/test_threads.py`. Differences and things found:
- **Who's in a thread needs the Server Members intent.** `Thread.fetch_members()` only returns other members if the application has Server Members switched on in the Developer Portal (discord.py `threads.py`). The GM chose that over the bot keeping its own record, so the list can't go stale. The bot doesn't *request* the intent on its gateway connection: that would stop it from connecting at all if the switch were off. Without the switch, `/thread list` sees only the bot and says how to fix it.
- The bot's first message in a new thread @mentions the player, and `/thread add` @mentions the added player, so they're notified. `close` and `reopen` post a 🔒/🔓 line, so players know why they can't write.
- `close` archives and locks. `add` and `remove` unarchive first but leave a lock alone.
- A thread deleted in Discord is forgotten the next time a command touches it.
- Scheduled messages into an archived thread unarchive it first (`deliver()`).
- Bot permissions were already in the invite (Create Private Threads, Manage Threads, Send Messages in Threads) from whispers.

## The plan

A lasting, private side channel for one player, or a few, plus the GM. Examples: "Thorin's dreams", "The rogues' guild". The GM is always a member, so they see the whole conversation without any relaying. The GM can add and remove players at any time.

## Commands

| Command | What it does |
|---|---|
| `/thread new <name> <player> [channel]` | Creates a private thread under `channel` (default: the current one) and adds the bot, the GM and the player. More players can be added afterwards with `/thread add`. |
| `/thread add <player> [thread]` | Adds a player. With no `thread`, uses the thread the command was typed in. |
| `/thread remove <player> [thread]` | Removes a player. They can no longer see it. |
| `/thread close [thread]` | Archives and locks it. It's kept for the record and can be reopened. |
| `/thread reopen <thread>` | Unarchives and unlocks it. |
| `/thread list` | Shows the GM's private threads and who is in each. Only the GM sees it. |

`thread` options should autocomplete from the threads the bot created. Typing the command inside the thread is the easy route.

## Details

- Create with `channel.create_thread(name=..., type=discord.ChannelType.private_thread, invitable=False, auto_archive_duration=10080)`. `invitable=False` means players can't add other people. The bot can always add and remove members in threads it created.
- **Archiving:** Discord auto-archives after the inactivity period, at most 7 days. Archived threads are hidden but not lost, and any message unarchives them. Adding or removing members needs an unarchived thread, so `add` and `remove` should unarchive first (`thread.edit(archived=False)`).
- **Membership is limited by channel access.** A player can only be added if they can view the parent channel. Check `parent.permissions_for(member).view_channel` and say so clearly if they can't.
- **Who can see private threads:** members, plus anyone with **Manage Threads** in that channel. Players shouldn't have Manage Threads. Mention this in the README.
- **Bot permissions to add to the invite** (README step 3): Create Private Threads, Send Messages in Threads (already there), and Manage Threads (needed for `close`/lock and to see threads it didn't make).
- **Storage:** `data/threads.json` maps thread ID to `{name, parent_id, created_by, created_at}` for `list` and autocomplete. Membership comes from Discord (`thread.fetch_members()`), so the file can't go stale.
- **Existing commands already work in threads:** `/say` and `/schedule new` accept a thread as `channel`. Scheduling into an archived thread should unarchive it before posting. Check this in `deliver()`.
- Same permission checks as the other commands: `default_permissions(manage_guild=True)` and `guild_only()`.

## Related

- [Whisper](whisper.md): each player already gets a bot-managed private notes thread for whispers. `/thread` is for everything else: group side channels, and threads the GM opens and closes by hand.
