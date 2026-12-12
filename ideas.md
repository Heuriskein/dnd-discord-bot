# Ideas

An index of planned features. Each one has its full plan in `ideas/`. When a feature is built, update its status here and in its file rather than deleting it, so the reasoning is kept.

| Idea | Status | Summary |
|---|---|---|
| [Private threads](ideas/private-threads.md) | Planned | `/thread new/add/remove/close/reopen/list`: lasting private side channels for one or more players plus the GM. The GM can add and remove players. |
| [Whisper](ideas/whisper.md) | Built (one player) | `/whisper`: a secret note to one player, now or scheduled, in that player's private notes thread. Nobody else can tell it exists, and the player replies in the same thread. An optional GM log channel records each note. Planned: `/whisper-group`. |
| [Checks](ideas/checks.md) | Building: `/roll` built | `/roll`, `/character` (modifiers from D&D Beyond, with manual overrides) and `/check`: the GM writes success and failure text for a skill check, and the bot rolls it or gives the player a roll button. Modes: player, auto or secret. The DC can be hidden, shown after or shown before. Results go to the channel or the player's notes thread. |
| [Scenes](ideas/scenes.md) | Planned | `/scene new`: the GM writes a situation and its outcomes, a player replies in plain language, and Claude Haiku 5.5 picks the matching outcome. The bot posts the GM's text for it, and calls the GM when an outcome needs them or nothing fits. A smaller first step towards NPC voices. |
| [NPC voices](ideas/npc-voices.md) | Planned | Claude Haiku 5.5 answers in character as GM-defined NPCs, in private conversations the GM sets up. One NPC can be in many conversations, each with its own memory, and facts cross between them only through GM notes. |

## Build order

1. **Private threads.** Most of the value, simplest to build, and no privileged intents. The GM sees everything naturally.
2. **Whisper:** one player, a private notes thread per player (replies included), log channel. **Built.**
3. **`/whisper-group`.**
4. **Checks:** `/roll` (**built**), then `/character` with manual values and `/check`, then the D&D Beyond fetch. No Claude and no Message Content intent.
5. **Scenes.** The first feature that uses Claude. It builds the shared Haiku client, the API key setup and the budget tracking at low risk, because the model only sorts replies.
6. **NPC voices.** Builds on private threads, the log channel, the Message Content intent and the parts built for scenes.
