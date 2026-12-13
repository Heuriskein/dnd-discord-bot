# Checks: dice, D&D Beyond characters, and text that depends on a roll

**Status:** **Built:** `/roll`, `/character` (with the D&D Beyond fetch) and a quick `/check`. **Checks with a DC and success/failure text moved into [scenes](scenes.md)**: their engine is built, and scenes will create them. Back to the [ideas index](../ideas.md).

The GM sets up an ability check for a player in advance: the skill, the DC, and what happens on a success and on a failure. The bot rolls it, or asks the player to, and posts the matching text. Each player's modifiers come from their D&D Beyond character.

Example: *"Make a Perception check."* The player clicks **🎲 Roll Perception** and gets *"Perception: 12 + 5 = **17**"*. Then comes the success text, *"Under the dust, a trapdoor."* The GM gets a DM with the roll, the DC and which text was posted.

No Claude and no Message Content intent. Players don't type anything to the bot, they only click a button. So checks come before [scenes](scenes.md), and scenes will reuse them later.

## Decisions

- **The GM writes every word players see.** The bot adds only the roll line and, if the GM chooses, the DC.
- **Three modes, chosen per check:**

  | Mode | What the player sees |
  |---|---|
  | `player` | A prompt and a roll button. After they click: their roll, then the result text. |
  | `auto` | The bot rolls right away and posts the roll and the result text. No waiting. |
  | `secret` | Only the result text. No roll, no DC and no sign that a check happened. |

  **"The player rolls but doesn't see the number" was considered and dropped.** The player already knows a check happened because they clicked, and the result text tells them how it went. Hiding the number only annoys them. What's worth having is a check the player doesn't know about, and that's `secret`.
- **Secret checks depend on the writing.** They only work if the failure text reads as if nothing happened (*"He seems sincere"*, not *"You can't tell if he's lying"*). The `/check` box says so when the mode is `secret`.
- **DC visibility, chosen per check:** `hidden` (default), `after` (*"17 vs DC 15: success"*) or `before` (*"Perception check, DC 15"* in the prompt, and in the result line too). Ignored for `secret`.
- **The GM always sees** the roll, the modifier breakdown and the DC, in a DM like every other confirmation.
- **Where it goes:** the channel (everyone sees it) or the player's notes thread (only they see it). The notes thread reuses `GMBot.notes_thread` from [whisper](whisper.md). The notes thread makes *"you alone notice the sigil on his ring"* possible.
- **Nat 20 and nat 1** follow the rules as written: an ability check has no automatic success or failure. The GM's DM marks them so the GM can choose to make more of it.
- **Players' characters are set to Public on D&D Beyond.** Confirmed by the GM. Manual values still override anything fetched.

## Dice

The [`d20`](https://pypi.org/project/d20/) library (MIT). It's Avrae's dice engine: `1d20+5`, `2d20kh1` for advantage, `4d6kh3`, and a readable breakdown. It goes in `requirements.txt`. Don't write a parser.

**Built:** `/roll <dice> [label] [secret] [channel]`, in `dice.py` (tested in `tests/test_dice.py`) and `bot.py`. It's posted as *"🎲 **Goblin attack**: 1d20 (14) + 5 = **19**"*, with mentions off. **Players can use it too.** Rolls are **public by default**, the GM's included (GM's decision, 2026-12-13; they used to be secret by default for the GM). `secret:True` makes a roll an ephemeral reply only the roller sees. The GM's public rolls are posted as the bot. Players' are posted as a reply to their own command so Discord shows who rolled (a player can't post text that looks like the GM's). Only the GM can pick a `channel`. "GM" means on `ALLOWED_USER_IDS` if set, otherwise Manage Server (`is_gm`). `/roll` is in `PLAYER_COMMANDS`, which `GMTree.interaction_check` lets through. When posted in another channel, the GM also gets the roll by DM. When a roll with every die shown would go over 2000 characters, only the dice typed and the total are shown.

## Characters

**Built** in `character.py` and `bot.py`, tested in `tests/test_character.py` against a real public character (`tests/fixtures/ddb-5208137.json`, trimmed). Differences from the plan below:
- **The endpoint works** (checked 2026-12-12). It returns `{"success": true, "data": {...}}`.
- **Item ids are only unique per kind of item** (armor 12 and weapon 12 both exist), so item modifiers are matched on `componentId` + `componentTypeId` against the item's `definition.id` + `definition.entityTypeId`.
- **`characterValues` also holds custom names (typeId 8) and notes (9).** Only the typeIds for skill and save adjustments (23–27, 38–41, taken from community tools and still unchecked) trigger the "manual adjustments" warning. The bot doesn't apply them.
- **Campaign Only characters:** an optional `DDB_COBALT_SESSION` in `.env` (the GM's D&D Beyond login cookie) is traded at `auth-service.dndbeyond.com/v1/cobalt-token` for a short-lived bearer token, so the bot reads characters as the GM. D&D Beyond has no personal access tokens. **Works:** tested 2026-12-12 on a Campaign Only character the GM doesn't own.
- `/character` replies are ephemeral (lookups, like `/schedule list`), not DMs.

### Linking

`/character link player:<member> url:<D&D Beyond character URL>`. The GM links each player once. The bot fetches the sheet, works out the modifiers, and replies (only the GM sees it) with a table to check: ability scores and modifiers, saves, the 18 skills, passive Perception and proficiency bonus. Values marked ✱ come from a manual override.

| Command | What it does |
|---|---|
| `/character link player url` | Link and fetch. Linking again replaces the old link. |
| `/character show player` | The table above. |
| `/character set player stat value` | Manual override of one value, e.g. `perception 7`. `value:clear` removes the override. |
| `/character refresh [player]` | Fetch again, e.g. after a level-up. Without a player, refresh everyone. Overrides are kept. |
| `/character unlink player` | Forget the character. |

A player with no linked character can still have every value set by hand. D&D Beyond is a convenience, not a requirement.

### Fetching (unofficial, may break)

D&D Beyond has **no public API**. The endpoint is undocumented, and Avrae and other tools have used it for years:

```
GET https://character-service.dndbeyond.com/character/v5/character/<id>
```

It returns JSON (`data` holds the character) for a character set to Public. The id is the number at the end of the character's URL. **Check it still works with one of the group's characters before writing the calculator.** If it stops working, `link` and `refresh` fail with a clear message, and stored values and overrides keep working.

Send a generic `User-Agent`, fetch only when the GM asks (never on every roll), and use `aiohttp` (already a discord.py dependency).

### Working out the modifiers

The JSON gives parts, not totals. The bot adds them up:

- **Ability scores:** `stats` (ids 1–6 = STR, DEX, CON, INT, WIS, CHA) + `bonusStats`, unless `overrideStats` is set. Then add every modifier in `modifiers.{race,class,background,item,feat}` with `type: "bonus"` and `subType: "<ability>-score"`. `type: "set"` (e.g. Headband of Intellect) raises a score to at least that value. Item modifiers count only if the item is equipped, and attuned if it needs attunement.
- **Proficiency bonus:** from total character level (sum of `classes[].level`).
- **Skills and saves:** modifiers with `type` `proficiency`, `expertise` or `half-proficiency`, and `subType` the skill (`sleight-of-hand`) or save (`dexterity-saving-throws`). Jack of All Trades shows up as `half-proficiency` on `ability-checks`. Flat `bonus` modifiers (e.g. a Cloak of Protection on saves) are added.
- **`characterValues`:** the sheet's own manual overrides and bonuses. Respect them.

This handles ordinary characters. Unusual features may come out wrong, which is why the bot shows the table for the GM to check, and why `set` exists. **Before writing the calculator, save the group's real character JSON as test fixtures** in `tests/fixtures/` and test against the numbers their sheets show.

### Storage

`data/characters.json`, keyed by player id: D&D Beyond id, character name, the computed values, overrides, and when it was last fetched. Rolls use computed values with overrides on top.

## `/check`: two features, split

Building `/check new` showed it was two features:

1. **"Roll my Perception without looking anything up."** Now `/check <skill> [player] [roll] [secret]`, for everyone. Players roll their own linked character, and the GM can name a player. `secret` follows the same rule as `/roll` (unset: secret for the GM, public for players), through one shared `post_roll()` in `bot.py`. The roll line uses the character's name: *"🎲 **Darret** · Perception: 1d20 (12) + 4 = **16**"*.
2. **Checks with a DC and success/failure text.** These need a lot of setup (11 settings, more than a Discord form's 5 fields, and texts with line breaks, which slash command options can't hold). As a slash command that meant a two-step command-then-form. **The GM decided these belong in scenes,** written ahead of time, not typed at the table. `/check new/list/roll/cancel` were removed before release.

**The engine for (2) is built and tested, and waiting for scenes:** `checks.py` (`CheckStore`, `resolve`, `player_message`, `gm_report`, `button_label`) and in `bot.py` `CheckButton` (a `DynamicItem`, `check:<id>`, so it survives restarts), `post_check_prompt`, `resolve_check`, `set_check_button` and `log_to_gm_channel`. What it does:
- Modes: player rolls (a button), auto, secret (only the text is posted, nothing posted for a blank failure). DC hidden, shown after or shown before. Advantage and disadvantage.
- Only the player or the GM can click. A double click rolls once. If a roll fails, the button comes back and the GM is told.
- The result replies to the prompt if the bot has Read Message History (now in `invite_link.py`), else a plain message.
- The GM gets everything by DM (roll, DC, result, natural 20/1, what was posted), copied to the log channel if set.
- A natural 20 isn't an automatic success. The modifier is read at roll time.
- **Button clicks don't go through `GMTree.interaction_check`.** discord.py sends slash commands to the tree and component clicks to the view store (`state.py`, `parse_interaction_create`), so players can click with no change.

### The original plan for `/check new`, kept for the reasoning

**Built** as `/check new` (a group, like `/schedule`, so `list`, `roll` and `cancel` fit beside it), in `checks.py` and `bot.py`, tested in `tests/test_checks.py`. Differences from the plan below:
- **Button clicks don't go through `GMTree.interaction_check`.** discord.py sends slash commands to the tree and component clicks to the view store (`state.py`, `parse_interaction_create`), so players can click without any change.
- The player-mode prompt @mentions the player, so they're notified. That's the only text the bot adds to the GM's prompt.
- The result is a reply to the prompt if the bot has Read Message History (now in `invite_link.py`), else a plain message.
- The roll line shows the dice as `/roll` does: *"🎲 **Thorin** · Perception: 1d20 (12) + 5 = **17**"*.
- A check is removed from `data/checks.json` once it's rolled or cancelled. A click after that gets "already rolled or cancelled".
- If a roll fails (e.g. the player's value was removed), the button comes back, and the GM is told to fix it and use `/check roll`.

`/check player:<member> skill:<autocomplete> dc:<n> mode:<player|auto|secret> show_dc:<hidden|after|before> [roll:<normal|advantage|disadvantage>] [where:<channel|notes>] [channel]`

- **`skill`** uses autocomplete, not choices. 18 skills + 6 abilities + 6 saves is more than Discord's 25 choices. Initiative can be one of them.
- **`where`**: `channel` posts in `channel` (default: where the command was typed). `notes` posts in the player's notes thread.
- A box then opens with:
  1. **Prompt** (optional, `player` mode only): shown above the button, e.g. *"Something about the floor feels off."* Default: *"Make a Perception check."*
  2. **On success**: posted word for word.
  3. **On failure**: posted word for word. Optional: blank means nothing is posted on failure. That's often right for `secret`.

Success means total ≥ DC.

### Player mode

The bot posts the prompt and a **🎲 Roll Perception** button (`(DC 15)` added if `show_dc:before`).

- Only the target player and the GM can click. Anyone else gets *"This roll is for Thorin."*, visible only to them.
- On click: the button is disabled, and the bot posts the roll line and the result text below the prompt.
- The button is a `DynamicItem` with custom_id `check:<id>`, so it keeps working after a restart.
- **About `GMTree.interaction_check`:** [scenes](scenes.md) says it would block players' button clicks. I believe discord.py runs the tree's check only for slash commands and autocomplete, and component clicks go to the view store. Check this when building, with a button test from a non-GM account.

### Auto and secret modes

Rolled when the box is submitted. `auto` posts the roll line and the result. `secret` posts only the result text, or nothing for a blank failure.

### Roll line

*"🎲 **Thorin**, Perception: 12 + 5 = **17**"* · with `show_dc:after`: *"… = **17** vs DC 15: success"* · with advantage, both dice are shown: *"(12, ~~4~~) + 5"*.

### Report to the GM

A DM, like every other confirmation: *"Thorin, Perception (secret), DC 15: rolled 12 + 5 = 17, **success**. Posted: 'Under the dust, a trapdoor.'"* with a link. If `GM_LOG_CHANNEL_ID` is set, the same goes to the log channel. A check without a modifier for that skill (no character linked, nothing set) fails at `/check` time and tells the GM to run `/character link` or `set`.

### Managing checks

| Command | What it does |
|---|---|
| `/check list` | Player-mode checks still waiting for a click. |
| `/check roll <n>` | Roll it now for the player, e.g. if they're away. |
| `/check cancel <n>` | Remove the button and post nothing. |

Numbers get autocomplete, as `/schedule` does. Stored in `data/checks.json`: `next_id`, and per check the player, skill, DC, mode, DC visibility, advantage, where (channel or thread id and message id), prompt, success and failure texts, state (`waiting` or `done`), the roll and `created_by`.

## Build order

1. **`/roll`** and the `d20` dependency. **Built.**
2. **`/character`** with manual `set` and `show` only, then `/check` in all three modes, using manual values. Usable end to end with no D&D Beyond.
3. **D&D Beyond fetch:** check the endpoint, save fixtures, write the calculator with tests, add `link` and `refresh`.

## Built after the split

- **`/check <skill> everyone:Whole party`** (GM only): rolls every linked character at once, highest first, for "does anyone notice?". **`everyone:Everyone here`** rolls only the characters of people in this thread (its members) or channel (who can see it). **`player2`–`player4`** and **`character`–`character4`** roll named players or characters (by name, autocompleted; exact whole name only, any case) together (Discord has no repeatable options). Players may use `character` only for their own. Public by default like other rolls. A D&D Beyond character linked to two players is rolled once. Output is one ordinary `/check` line per character, highest first, with no header (GM's decision: it shouldn't be obvious it was a group roll). Players with no character or no value for the skill are left out silently. (`checks.group_check`.)
- **`/character list`:** every character and its player, flagging a character linked to more than one player.

## Future ideas (probably never)

The GM's view: these are unlikely to be built. Kept so the thinking isn't lost. Most need text that depends on a roll, so they'd belong to [scenes](scenes.md#checks-in-scenes).

- **Group checks with per-player text:** each player gets their own result text, or one result if half the group succeeds.
- **Contested checks:** player vs. player, or player vs. an NPC modifier the GM gives.
- **Scheduled checks** through `/schedule`.
- **Tiers:** extra text for beating the DC by 5 or more, or for failing by 5 or more.
- **Saving throws with damage:** *"DEX save DC 14, 3d6 fire, half on success"*.
- **Applying D&D Beyond's manual adjustments** (`characterValues`) rather than only warning about them. Needs a sheet with a manual adjustment to see how it's stored.

## Related

- [Whisper](whisper.md): the notes threads that `where:notes` uses.
- [Scenes](scenes.md): reuses checks for outcomes that need a roll.
