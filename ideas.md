# Ideas

An index of planned features. Each one has its full plan in `ideas/`. When a feature is built, update its status here and in its file rather than deleting it, so the reasoning is kept.

| Idea | Status | Summary |
|---|---|---|
| [Private threads](ideas/private-threads.md) | Planned | `/thread new/add/remove/close/reopen/list`: lasting private side channels for one or more players plus the GM. The GM can add and remove players. |
| [Whisper](ideas/whisper.md) | Planned | `/whisper` and `/whisper-group`: one-off secret notes sent by DM, with a Reveal button when DMs are closed. A GM log channel records each note and relays players' replies. |

## Build order

1. **Private threads.** Most of the value, simplest to build, and no privileged intents. The GM sees everything naturally.
2. **Whisper, phase 1:** one player, DM, Reveal fallback, log channel.
3. **Whisper, phase 2:** reply relay (needs the Message Content intent) and `/whisper-group`.
