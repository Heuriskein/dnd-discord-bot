# `/whisper`: a secret note to one player

**Status:** **built** for one player, with replies, now or scheduled, in a private notes thread per player, with an optional log channel. `/whisper-group` is planned. Back to the [ideas index](../ideas.md).

The GM sends a player something only they can see: a secret, a perception result, or a note from an NPC.

What's decided:
- **Other players must not be able to tell a note exists.** This ruled out the original "Reveal button in the channel" idea. Anyone could see that message, even if only the target could open it. Discord has no way for a bot to place a message in a channel that only one person sees. Ephemeral messages exist only as replies to something that person clicked or typed.
- **Threads, not DMs.** The first version DMed the player and used a private thread only if their DMs were closed. Players naturally reply to a DM, though, and the bot would have had to relay each reply to the GM without its context: many other things happen in the GM's DMs with the bot in between. In a private thread, the notes and replies sit together in order, the GM is a member and sees everything, and the bot relays nothing.
- **Nothing added to notes.** No header, and no @mention after the thread's first message. (A "secret note from the GM" header was tried and dropped as clunky.) So players and the GM should set each notes thread to **All Messages** notifications. The bot doesn't send its own "Thorin replied" alerts: the GM decided Discord's notifications are enough.
- A whisper can go to **several players** eventually. That isn't the usual case, so a clunkier UX is fine for it.

## Built

`/whisper <player> [attachment]` opens a form with the message (up to 2000 characters) and an optional **When** box. A blank When sends the note now. A time schedules it in `data/schedule.json`, as `/schedule new` does, with `"kind": "whisper"` and `"target_id"`. Picking a bot gets "Bots can't receive whispers." Discord's member picker can't be filtered to leave bots out.

Delivery (`GMBot.send_whisper`, `GMBot.notes_thread`):
1. **Find or create the player's private notes thread.**
   - The bot creates it on first use in `NOTES_CHANNEL_ID`. If that isn't set, it uses the channel `/whisper` was typed in, or that channel's parent if it's a thread. The thread uses `type=private_thread`, `invitable=False` and a week's auto-archive, and it's named "GM Notes - <player>".
   - It adds the player and the GM. Its first message @mentions the player and explains the thread.
   - Creating a private thread posts nothing in the parent channel, so nobody else sees a trace. Anyone with Manage Threads can still see private threads.
   - The player → thread map is in `data/note-threads.json`, so later notes reuse the thread. An archived thread is unarchived. A deleted thread is replaced.
   - It fails with a reason the GM can act on if: the channel isn't a text channel, the player can't see it, or the bot lacks Create Private Threads or Manage Threads.
2. **Post the note** exactly as written, with its file if there is one.
3. **Report** to the GM by DM, with a link to the thread, like every other confirmation. The form closes silently. A scheduled whisper that can't be delivered is held back and flagged in `/schedule list`. Discord hiccups are retried.
4. **Log:** if `GM_LOG_CHANNEL_ID` is set, the note is copied there with where it went. Mentions are suppressed in the copy. If the copy fails (usually because the bot can't see the private log channel), the report to the GM says why.

No player-facing buttons, no Message Content intent and no `on_message` are needed.

Tests: `tests/test_whisper.py` fakes Discord with mocks. It covers creating, reusing, unarchiving and replacing the thread, `NOTES_CHANNEL_ID`, the failure cases, long notes, attachments and log-channel problems.

## Planned

- **`/whisper-group`:** the bot replies privately with a `discord.ui.UserSelect` (`max_values=25`) and a **Write message** button that opens the message box. Each player gets the note in their own notes thread, and the report lists each one. Store as `"target_ids"`, or as one scheduled item per player. Alternatively, a group note could go to one shared private thread for those players, which overlaps with [private threads](private-threads.md).
- **Optional alerts to the GM**, if Discord's notifications turn out unreliable: an `on_message` for messages in notes threads that DMs the GM a link to the reply, once per thread until the GM or bot posts again. Message events carry the author and a jump URL without the Message Content intent.

## Related

- [Private threads](private-threads.md): the general `/thread` commands. A player's notes thread is a special case that the bot manages itself.
- [NPC voices](npc-voices.md) and [scenes](scenes.md) also run in private threads.
