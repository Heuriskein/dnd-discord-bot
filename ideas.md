# Ideas

An index of planned features. Each one has its full plan in `ideas/`. When a feature is built, update its status here and in its file rather than deleting it, so the reasoning is kept.

| Idea | Status | Summary |
|---|---|---|
| [Private threads](ideas/private-threads.md) | Planned | `/thread new/add/remove/close/reopen/list`: lasting private side channels for one or more players plus the GM. The GM can add and remove players. |
| [Whisper](ideas/whisper.md) | Phase 1 built | `/whisper`: a secret note to one player, now or scheduled, by DM, or in a private notes thread when their DMs are closed, so nobody else can tell it exists. An optional GM log channel records each note. Planned: relaying replies, and `/whisper-group`. |
| [Scenes](ideas/scenes.md) | Planned | `/scene new`: the GM writes a situation and its outcomes, a player replies in plain language, and Claude Haiku 5.5 picks the matching outcome. The bot posts the GM's text for it, and calls the GM when an outcome needs them or nothing fits. A smaller first step towards NPC voices. |
| [NPC voices](ideas/npc-voices.md) | Planned | Claude Haiku 5.5 answers in character as GM-defined NPCs, in private conversations the GM sets up. One NPC can be in many conversations, each with its own memory, and facts cross between them only through GM notes. |

## Build order

1. **Private threads.** Most of the value, simplest to build, and no privileged intents. The GM sees everything naturally.
2. **Whisper, phase 1:** one player, DM, private-thread fallback, log channel. **Built.**
3. **Whisper, phase 2:** reply relay (needs the Message Content intent) and `/whisper-group`.
4. **Scenes.** The first feature that uses Claude. It builds the shared Haiku client, the API key setup and the budget tracking at low risk, because the model only sorts replies.
5. **NPC voices.** Builds on private threads, the log channel, the Message Content intent and the parts built for scenes.
