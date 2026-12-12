# `/whisper`: a one-off secret note

**Status:** phase 1 **built** (one player, now or scheduled, DM or private thread, optional log channel). Phase 2 (replies, groups) is planned. Back to the [ideas index](../ideas.md).

The GM sends a player something only they can see: a secret, a perception result, or a note from an NPC.

What's decided:
- **Other players must not be able to tell a note exists.** This rules out the original "Reveal button in the channel" fallback. Anyone could see that message, even if only the target could open it. Discord has no way for a bot to place a message in a channel that only one person sees. Ephemeral messages exist only as replies to something that person clicked or typed.
- A whisper can go to **several players** eventually. That isn't the usual case, so a clunkier UX is fine for it.
- The **GM should see the whole conversation**, including players' replies (phase 2).

## Phase 1: built

`/whisper <player> [channel] [attachment]` opens a form with the message (up to 2000 characters) and an optional **When** box. A blank When sends the note now. A time schedules it in `data/schedule.json`, as `/schedule new` does, with `"kind": "whisper"` and `"target_id"`.

Delivery (`GMBot.send_whisper`):
1. **DM** the player the message exactly as written, with no header. (A header was tried and dropped as clunky.)
2. **If DMs are closed** (`discord.Forbidden`), post the note in the player's **private notes thread** (`GMBot.notes_thread`):
   - The bot creates it on first use in `channel` (or its parent, if `channel` is a thread): `type=private_thread`, `invitable=False`, a week's auto-archive. It's named "<player> · notes". The bot adds the player and the GM.
   - Creating a private thread posts nothing in the parent channel, so nobody else sees a trace. Anyone with Manage Threads can still see private threads.
   - The player → thread map is in `data/note-threads.json`, so later notes reuse the thread. An archived thread is unarchived. A deleted thread is replaced.
   - It fails with a reason the GM can act on if: `channel` isn't a text channel, the player can't see `channel`, or the bot lacks Create Private Threads or Manage Threads.
3. **Report** to the GM by DM, so nothing is left in the channel where they typed the command: the form closes silently (`defer()` on a modal submit is a deferred update). Problems they need to act on (a bad time, an undeliverable note) stay as only-you-can-see replies, as does the report if the GM's own DMs are closed. A scheduled whisper that can't be delivered is held back and flagged in `/schedule list`, like any failed scheduled message. Discord hiccups are retried.
4. **Log:** if `GM_LOG_CHANNEL_ID` is set, the note is copied there with how it was delivered. Mentions are suppressed in the copy.

Not needed after all: the Reveal button, `data/whispers.json`, `DynamicItem`, and the `GMTree.interaction_check` change. There are no player-facing buttons in phase 1.

Tests: `tests/test_whisper.py` fakes Discord with mocks. It covers DM, the thread fallback, reuse and unarchiving, replacing a deleted thread, the failure cases, long notes and attachments.

## Phase 2: planned

- **Player replies:** when a player answers the bot's DM, relay it to the log channel:
  > 💬 **Thorin replied:** *their text* (attachments re-uploaded or linked)

  This needs **DM message events** and the **Message Content intent**. Message Content is privileged: turn it on under Developer Portal → Bot → Privileged Gateway Intents **before** deploying the code. It needs no approval for bots in fewer than 100 servers. In code: `intents.message_content = True`, `intents.dm_messages = True`, plus an `on_message` that ignores the bot itself. Replies in a player's notes thread are already visible to the GM, so they may not need relaying.
- **The GM replying back:** a `/whisper` to the same player covers it. Later, maybe add a **Reply** button on each relayed message that opens the message box, sends the text to that player, and logs it. (A button the GM clicks is fine as is: `interaction_check` already lets the GM through.)
- **`/whisper-group`:** the bot replies privately with a `discord.ui.UserSelect` (`max_values=25`) and a **Write message** button that opens the message box. Each player is delivered to separately, by DM or their own notes thread, and the report lists each one. Store as `"target_ids"`, or as one scheduled item per player.
- Players whose DMs are closed already have a two-way channel: their notes thread.

## Related

- [Private threads](private-threads.md): the general `/thread` commands. A player's notes thread is a special case that the bot manages itself.
- [NPC voices](npc-voices.md) and [scenes](scenes.md) use the same log channel and Message Content intent.
