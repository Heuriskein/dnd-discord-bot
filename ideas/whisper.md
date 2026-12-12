# `/whisper`: a one-off secret note

**Status:** planned, not built. Back to the [ideas index](../ideas.md).

The GM sends one player, or several, something only they can see: a secret, a perception result, or a note from an NPC.

What's decided:
- A whisper can go to **several players**. That isn't the usual case, so a clunkier UX is fine for it.
- The **GM should see the whole conversation**, including players' replies.

## Commands

| Command | What it does |
|---|---|
| `/whisper <player> [channel] [attachment] [when]` | The common case: one player. Opens the message box. Leaving out `when` sends it now. A `when` value schedules it (parsed with `parse_when`, as in `/schedule`). Or the time goes in the modal, as `ScheduleModal` does. |
| `/whisper-group [channel] [attachment] [when]` | Several players, with a clunkier flow: the bot replies ephemerally with a **user select menu** (`discord.ui.UserSelect`, `max_values=25`) and a **Write message** button that opens the message box. |

Another way to do groups would be optional `player2` to `player5` options on `/whisper`. That's simpler but clutters the common case. Use the select menu.

## Delivery, for each player

1. **Try a DM.** `member.send(content, files=...)`.
2. **If that fails** (`discord.Forbidden`), **fall back to a Reveal button** in `channel`:
   > 📜 @Thorin, the GM has a secret note for you. **[Reveal]**

   For a group, post one message that mentions every player whose DM failed. Each player's click shows the note as an **ephemeral** reply that only they see. Anyone else who clicks gets "This note isn't for you."
3. **Report to the GM:** "Thorin: DM ✓, Mira: DMs closed → Reveal button in #tavern, Bob: not in this server".

Option: a `reveal_only:True` flag that skips DMs and always uses the button.

## The GM sees the conversation

- **Record of what was sent:** every whisper is posted to a **GM log channel** (`GM_LOG_CHANNEL_ID` in `.env`, a private channel only the GM can see):
  > 🤫 **To Thorin, Mira**: *the note text* (Thorin: DM, Mira: Reveal)

  With no log channel set, the bot DMs the GM a copy instead.
- **Player replies:** when a player answers the bot's DM, relay it to the log channel:
  > 💬 **Thorin replied:** *their text* (attachments re-uploaded or linked)

  This needs **DM message events** and the **Message Content intent**. Message Content is privileged: turn it on under Developer Portal → Bot → Privileged Gateway Intents. It needs no approval for bots in fewer than 100 servers. In code: `intents.message_content = True`, `intents.dm_messages = True`, plus an `on_message` that ignores the bot itself and non-DM messages.
- **The GM replying back:** a `/whisper` to the same player covers it. Later, maybe add a **Reply** button on each relayed message that opens the message box, sends the text to that player's DMs, and logs it.
- Players whose DMs are closed can't reply through the bot. If a back-and-forth is expected, the report to the GM could suggest "Use a private thread instead?" with a button that runs `/thread new` for those players. See [private threads](private-threads.md).

## Storage and restarts

- Scheduled whispers go in the existing `data/schedule.json` with `"kind": "whisper"` and `"target_ids": [<user ids>]`. `channel_id` is still saved, as the place the Reveal fallback gets posted.
- Revealed notes need to outlive the send: keep them in `data/whispers.json` (`{id, target_ids, content, files, created_at}`). Files go in `data/files/`.
- Reveal buttons must keep working after a restart. Use a `discord.ui.DynamicItem` button with `custom_id` `whisper:<id>`, registered once in `setup_hook` (`self.add_dynamic_items(...)`), so one registration handles every note.
- **The current permission check blocks the Reveal button:** `GMTree.interaction_check` rejects every interaction from users not on `ALLOWED_USER_IDS` when that list is set, and that includes button clicks, so players couldn't press Reveal. Limit the check to application commands, or let `whisper:` custom IDs through. See [NPC voices](npc-voices.md), which needs the same fix.
- Expiry: keep notes until the GM deletes the Reveal message, or add a `/whisper cleanup` that drops notes older than N days. Ephemeral replies can be revealed again, so a note shouldn't be deleted after the first click.

## Code changes, roughly

- `deliver()` in `bot.py`: branch on `item.get("kind")`. A whisper calls a new `deliver_whisper()`, which does the DMs, then the fallback, then the log and report. Report back to the GM through `tell_gm()` when it was scheduled.
- `ScheduleModal`: reuse it, with optional `target_ids`. Or write a `WhisperModal` that shares `message_box()`.
- `/scheduled list` and `edit` show the targets, for example `#4 🤫 to Thorin, Mira`. Changing targets in `edit` isn't needed: cancel and make a new whisper.
- Same permission checks as the other commands: `default_permissions(manage_guild=True)` and `guild_only()`.

## Phases

1. `/whisper` for one player, with DM, Reveal fallback and the log channel.
2. Reply relay (Message Content intent) and `/whisper-group`.
