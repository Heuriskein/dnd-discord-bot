# NPC voices: NPCs that answer in character

**Status:** planned, not built. Back to the [ideas index](../ideas.md).

Players talk to an NPC, such as "Grizzle the Barkeep", and a small model answers in character, posting under the NPC's own name and avatar. The GM doesn't have to be there for it. The GM sets up every conversation, sees all of them, and can step in at any time.

## Decisions

- **Model: Claude Haiku 5.5** (`claude-haiku-5-5`). It's small, fast and cheap, at $0.10 per million input tokens and $0.50 per million output tokens (as of late 2026). A typical reply is about 2,000 tokens in and 200 out, so roughly $0.0003 per reply.
- **Only the GM connects and disconnects** NPCs and players, at least for now. Players can only talk in conversations they've been connected to.
- **A conversation is one private space**, with **one NPC** and **any set of players**. The same NPC can be in many conversations at once, each private from the others:

  | Conversation | NPC | Players | Who can see it |
  |---|---|---|---|
  | #grizzle-party | Grizzle | A, B | A, B, GM |
  | #grizzle-a | Grizzle | A | A, GM |
  | #grizzle-b | Grizzle | B | B, GM |

- **Memory is separate for each conversation.** Grizzle in #grizzle-b knows nothing that happened in #grizzle-a. Hiding a thread isn't enough on its own, because the NPC could still leak what it heard elsewhere. Facts cross between conversations only when the **GM adds them to the NPC's sheet**, for example "Grizzle now knows A stole the amulet". After that, every conversation with that NPC knows the fact.

## Concepts

- **NPC sheet:** one per NPC, shared by every conversation it's in. It holds the name, avatar, personality, how they talk, what they know, secrets, things they'll never reveal, and GM notes (shared facts). Edited only by the GM.
- **Conversation:** a private thread from the [private threads](private-threads.md) feature, plus an attached NPC. It holds the thread ID, the NPC, whether it's paused, and its own memory summary. Membership (which players) is the thread's membership, managed by the GM.
- **Memory:** a short running summary for each conversation, such as "the party owes Grizzle 5gp; B asked about the cellar twice". The model gets the sheet, then the summary, then the last N messages. It doesn't get the full history.

## Commands (all GM-only)

| Command | What it does |
|---|---|
| `/npc create <name> [avatar]` | Creates an NPC and opens a form for the sheet. |
| `/npc edit <npc>` | Edits the sheet. |
| `/npc note <npc> <fact>` | Adds a shared fact that every conversation with this NPC will know. |
| `/npc list` / `/npc delete <npc>` | Lists NPCs, or deletes one. |
| `/npc start <npc> <name> <player> [channel]` | Creates a private thread named `name` with the NPC, the player and the GM. Add more players with `/thread add`. |
| `/npc attach <npc> [thread]` / `/npc detach [thread]` | Puts an NPC into an existing private thread, or takes it out. One NPC per conversation. |
| `/thread add <player>` / `/thread remove <player>` | Connects or disconnects players. These are the [private threads](private-threads.md) commands. |
| `/npc pause [thread]` / `/npc resume [thread]` | The NPC stops answering, so the GM can take over, then starts again. |
| `/npc say <npc> [thread]` | The GM writes a message by hand that's posted as the NPC, with its name and avatar. |
| `/npc forget [thread]` | Clears one conversation's memory. |

The GM-only lock uses the existing check: `ALLOWED_USER_IDS` and `GMTree.interaction_check`, plus `default_permissions(manage_guild=True)`.

**Important:** `GMTree.interaction_check` currently rejects *every* interaction from users not on the list when `ALLOWED_USER_IDS` is set, and that includes button clicks. Player-facing components (none exist yet; whispers ended up not needing one) must be exempt. Limit the check to application commands, or let specific `custom_id` prefixes through.

## When the NPC answers

- In a conversation it's attached to, the NPC answers **every message from a connected player**, unless the conversation is paused. It ignores the GM's messages by default, so the GM can talk in the thread. Option: a way for the GM to speak to the NPC, too.
- It ignores bots and webhooks, including itself and other NPCs, so NPCs can't get stuck replying to each other.
- **Debounce:** wait a few seconds after the last message, then answer once. Two players typing at once get one reply, not two.
- **Limits:** a maximum number of replies per conversation per minute, and a **monthly spend cap** (`NPC_MONTHLY_BUDGET_USD` in `.env`). The bot counts `usage` tokens from each response. When it hits the cap, NPCs go quiet in character ("Grizzle is busy with other customers") and the GM gets a DM.

## Guardrails (system prompt)

- The NPC knows only its sheet, the shared notes and this conversation. It must not invent major lore, hand out items or money, or make rules calls.
- **Escalating to the GM:** when a player asks for something only the GM can decide, the NPC stalls in character ("I'll have to ask the boss…") and the bot pings the GM in the log channel with a link. Implement it as a tool the model can call, for example `ask_gm(reason)`, with `tool_choice: auto`. Haiku 5.5 doesn't support forced tool choice, but the call doesn't need to be forced.
- Stay in character and keep replies short (a sentence or a paragraph). Set the length in the prompt.
- **Refusals:** check `stop_reason`. On `"refusal"`, post a neutral in-character deflection and log it to the GM. Haiku has no server-side fallback model.

## Posting as the NPC

- Use **webhooks**, so each NPC posts with its own name and avatar. Create one webhook per parent channel (`channel.create_webhook`) and send with `webhook.send(content, username=npc.name, avatar_url=..., thread=thread)`. Webhooks can post into private threads under that channel.
- **Avatar storage:** Discord attachment URLs expire, so `avatar_url` can't point at an upload. Options: give each NPC its own webhook with the avatar baked in (`create_webhook(name=..., avatar=bytes)`; Discord allows 15 webhooks per channel), or host the images somewhere stable. Decide when building.
- **Bot permissions to add to the invite:** Manage Webhooks. This also needs the private threads permissions and the **Message Content intent**, so the NPC can read what players write.

## Model call

- Use the official `anthropic` Python SDK (add it to `requirements.txt`), with `AsyncAnthropic`, since the bot is asyncio. `ANTHROPIC_API_KEY` goes in `.env`. The service runs as LocalSystem, so an API key is the right credential here, not a user sign-in.
- `model="claude-haiku-5-5"`, `output_config={"effort": "low"}` for chat. Its default effort is `medium`. Thinking is on by default. Leave it on and let low effort keep it brief.
- **Prompt caching:** use top-level auto caching and keep the request prefix stable. Put the system prompt and NPC sheet first, and the volatile memory and recent messages last. Note that the sheet changes when the GM adds a note, which resets the cache for that NPC. That's fine.
- No assistant prefill (not supported). Steer the format with the system prompt.
- **Updating memory:** every N messages, or when a conversation goes quiet, make a second small Haiku call: "update this summary with these new messages". Save the result to that conversation's memory file.
- Before writing code, check the current SDK details in the `claude-api` skill or the live docs. Don't work from memory.

## Storage

- `data/npcs.json`: NPC sheets and shared notes.
- `data/conversations.json`: thread ID → `{npc, paused, created_at}`.
- `data/npc-memory/<thread_id>.json`: that conversation's summary and message counter. Keeping it per conversation is what stops facts leaking between conversations.
- `data/npc-usage.json`: token totals for each month, for the spend cap.

## Visibility and the GM's view

- The GM is a member of every conversation's thread, so they see it all.
- Each NPC reply is also mirrored to the GM log channel (`GM_LOG_CHANNEL_ID`, from the [whisper](whisper.md) plan). This could be optional, since the GM can already read the threads.
- Anyone with **Manage Threads** can see private threads, so players must not have that permission.

## Depends on

1. [Private threads](private-threads.md): conversations are private threads, and the commands to connect and disconnect players.
2. The GM log channel and Message Content intent, from [whisper](whisper.md) phase 2. That work can be done as part of this feature if it comes first.
3. Ideally [scenes](scenes.md), a smaller feature that builds the shared parts first: the Haiku client (`llm.py`), `ANTHROPIC_API_KEY`, the budget tracking, alerts to the GM and reading player messages. A scene outcome could also hand a thread over to an NPC.
