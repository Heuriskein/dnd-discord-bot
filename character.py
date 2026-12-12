"""Characters: modifiers worked out from a D&D Beyond character sheet, plus the GM's manual overrides.

D&D Beyond has no public API. fetch_ddb() uses the undocumented endpoint its own site uses. It answers for
characters set to Public, or, given the GM's CobaltSession login cookie, for any character the GM can see
(their campaign's). compute() adds the sheet's parts up into final modifiers. Kept
apart from bot.py so it can be tested without Discord.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

DDB_URL = "https://character-service.dndbeyond.com/character/v5/character/{id}"
# Trades the CobaltSession login cookie for a token that lasts a few minutes. Unofficial, like DDB_URL.
DDB_TOKEN_URL = "https://auth-service.dndbeyond.com/v1/cobalt-token"

ABILITIES = ["strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"]   # D&D Beyond ids 1-6
SHORT = {a: a[:3].upper() for a in ABILITIES}

SKILLS = {      # D&D Beyond's slug: (name, ability)
    "acrobatics": ("Acrobatics", "dexterity"),
    "animal-handling": ("Animal Handling", "wisdom"),
    "arcana": ("Arcana", "intelligence"),
    "athletics": ("Athletics", "strength"),
    "deception": ("Deception", "charisma"),
    "history": ("History", "intelligence"),
    "insight": ("Insight", "wisdom"),
    "intimidation": ("Intimidation", "charisma"),
    "investigation": ("Investigation", "intelligence"),
    "medicine": ("Medicine", "wisdom"),
    "nature": ("Nature", "intelligence"),
    "perception": ("Perception", "wisdom"),
    "performance": ("Performance", "charisma"),
    "persuasion": ("Persuasion", "charisma"),
    "religion": ("Religion", "intelligence"),
    "sleight-of-hand": ("Sleight of Hand", "dexterity"),
    "stealth": ("Stealth", "dexterity"),
    "survival": ("Survival", "wisdom"),
}

# Every value a roll can use, keyed as stored: abilities ("wisdom"), saves ("wisdom-save"), skills, initiative.
STATS: dict[str, str] = {
    **{a: a.capitalize() for a in ABILITIES},
    **{f"{a}-save": f"{a.capitalize()} save" for a in ABILITIES},
    **{slug: name for slug, (name, _) in SKILLS.items()},
    "initiative": "Initiative",
}


class FetchFailed(Exception):
    """The character couldn't be fetched. The message says why, for the GM."""


# ---------------------------------------------------------------- D&D Beyond

def parse_ddb_id(text: str) -> int | None:
    """The character id from a D&D Beyond link (…/characters/12345678, …/characters/12345678/AbCd) or a bare id."""
    text = text.strip()
    if text.isdigit():
        return int(text)
    m = re.search(r"(?:dndbeyond\.com|ddb\.ac)/(?:profile/[^/]+/)?characters/(\d+)", text)
    return int(m.group(1)) if m else None


async def _token(session: aiohttp.ClientSession, cobalt: str) -> str:
    """A short-lived bearer token for the GM's D&D Beyond account, from their CobaltSession cookie."""
    async with session.post(DDB_TOKEN_URL, headers={"Cookie": f"CobaltSession={cobalt}"}) as resp:
        body = await resp.json(content_type=None) if resp.status == 200 else {}
    token = body.get("token") if isinstance(body, dict) else None
    if not token:
        raise FetchFailed("D&D Beyond didn't accept DDB_COBALT_SESSION in .env. It has probably expired "
                          "(it does when you log out of D&D Beyond). Copy a fresh one and restart the bot: see "
                          "\"When the cookie expires\" in the README. Values already saved still work")
    return token


async def fetch_ddb(character_id: int, cobalt: str = "") -> dict:
    """The character's JSON (the "data" part). Raises FetchFailed with a reason the GM can act on.

    With cobalt (the GM's CobaltSession cookie) it fetches as the GM, so characters in the GM's campaign
    work even if they're set to Campaign Only. Without it, only Public characters work."""
    url = DDB_URL.format(id=character_id)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                         headers={"User-Agent": "gmbot (Discord dice bot)"}) as session:
            headers = {"Authorization": f"Bearer {await _token(session, cobalt)}"} if cobalt else {}
            async with session.get(url, headers=headers) as resp:
                if resp.status in (401, 403):
                    raise FetchFailed(
                        "D&D Beyond won't share that character with your account. Check it's in your campaign"
                        if cobalt else
                        "D&D Beyond won't share that character. On D&D Beyond, open the character → "
                        "Home → Character Settings, and set Character Privacy to Public. (Or set "
                        "DDB_COBALT_SESSION in .env to read your campaign's characters: see the README)")
                if resp.status == 404:
                    raise FetchFailed("D&D Beyond has no character with that id. Check the link")
                if resp.status != 200:
                    raise FetchFailed(f"D&D Beyond didn't answer properly (HTTP {resp.status}). Try again later")
                body = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError) as e:
        raise FetchFailed(f"couldn't reach D&D Beyond ({e.__class__.__name__}). Try again later") from None
    except ValueError:
        raise FetchFailed("D&D Beyond sent something that isn't a character sheet. "
                          "Its site may have changed, so set values with /character set for now") from None
    if not isinstance(body, dict):
        body = {}
    data = body.get("data")
    if body.get("success") is False or not isinstance(data, dict) or "stats" not in data:
        message = body.get("message")
        raise FetchFailed(f"D&D Beyond refused: {message}" if message else
                          "D&D Beyond sent something that isn't a character sheet. "
                          "Its site may have changed, so set values with /character set for now")
    return data


# ---------------------------------------------------------------- working out the modifiers

def ability_mod(score: int) -> int:
    return (score - 10) // 2


def proficiency_bonus(level: int) -> int:
    return 2 + (max(level, 1) - 1) // 4


def _active_modifiers(data: dict) -> list[dict]:
    """Every modifier that applies: race, class, background, feats, conditions, and items that are equipped
    (and attuned, if they need it)."""
    groups = data.get("modifiers") or {}
    # An item modifier's componentId is the item's definition id. Ids are only unique per kind of item
    # (armor 12 and weapon 12 both exist), so match the kind too: componentTypeId = entityTypeId.
    worn: dict[tuple, bool] = {}
    for item in data.get("inventory") or []:
        definition = item.get("definition") or {}
        if item.get("equipped"):
            key = (definition.get("id"), definition.get("entityTypeId"))
            worn[key] = worn.get(key, False) or bool(item.get("isAttuned"))
    active = []
    for source, mods in groups.items():
        for m in mods or []:
            if source == "item":
                key = (m.get("componentId"), m.get("componentTypeId"))
                if key not in worn or (m.get("requiresAttunement") and not worn[key]):
                    continue
            active.append(m)
    return active


# characterValues typeIds that change a skill or save: override, misc bonus, magic bonus, proficiency level,
# ability used. The list also holds custom names (8) and notes (9), which don't matter here. These ids
# come from community tools, not D&D Beyond: check them against a sheet with a manual adjustment.
STAT_ADJUSTMENTS = {23, 24, 25, 26, 27, 38, 39, 40, 41}


def _by_id(entries) -> dict[int, int | None]:
    return {e.get("id"): e.get("value") for e in entries or []}


def compute(data: dict) -> dict:
    """Final modifiers from D&D Beyond's character JSON.

    Returns {"name", "level", "prof", "scores": {ability: score}, "values": {stat: modifier},
    "marks": {stat: "P" | "E" | "½"}, "warnings": [...]}. The stat keys are those in STATS."""
    mods = _active_modifiers(data)

    def matching(type_: str, sub: str) -> list[dict]:
        return [m for m in mods if m.get("type") == type_ and m.get("subType") == sub]

    # Ability scores: base + bonus field + modifiers, unless overridden. "set" (e.g. Headband of Intellect)
    # raises a score to at least its value.
    base, bonus, override = _by_id(data.get("stats")), _by_id(data.get("bonusStats")), _by_id(data.get("overrideStats"))
    scores = {}
    for n, ability in enumerate(ABILITIES, start=1):
        if override.get(n) is not None:
            scores[ability] = override[n]
            continue
        score = (base.get(n) or 10) + (bonus.get(n) or 0)
        score += sum(m.get("value") or 0 for m in matching("bonus", f"{ability}-score"))
        for m in matching("set", f"{ability}-score"):
            score = max(score, m.get("value") or 0)
        scores[ability] = score
    ab = {a: ability_mod(s) for a, s in scores.items()}

    level = sum(c.get("level") or 0 for c in data.get("classes") or []) or 1
    prof = proficiency_bonus(level)

    def amount(m: dict) -> int:
        """A bonus modifier's size. Some add an ability's modifier (statId) instead of a fixed value."""
        if m.get("value") is not None:
            return m["value"]
        stat_id = m.get("statId")
        return ab[ABILITIES[stat_id - 1]] if stat_id in range(1, 7) else 0

    def bonuses(*subs: str) -> int:
        return sum(amount(m) for sub in subs for m in matching("bonus", sub))

    def has(type_: str, *subs: str) -> bool:
        return any(matching(type_, sub) for sub in subs)

    def check_prof(sub: str, ability: str) -> tuple[int, str]:
        """Proficiency on an ability check: expertise, proficiency, or half (Jack of All Trades)."""
        if has("expertise", sub):
            return 2 * prof, "E"
        if has("proficiency", sub):
            return prof, "P"
        if has("half-proficiency-round-up", "ability-checks", f"{ability}-ability-checks"):
            return -(-prof // 2), "½"
        if has("half-proficiency", sub, "ability-checks", f"{ability}-ability-checks"):
            return prof // 2, "½"
        return 0, ""

    values, marks = {}, {}
    for a in ABILITIES:
        p, mark = check_prof(f"{a}-ability-checks", a)
        values[a] = ab[a] + p + bonuses("ability-checks", f"{a}-ability-checks")
        if mark:
            marks[a] = mark
    for a in ABILITIES:
        save_prof = has("proficiency", f"{a}-saving-throws")
        values[f"{a}-save"] = ab[a] + (prof if save_prof else 0) + bonuses("saving-throws", f"{a}-saving-throws")
        if save_prof:
            marks[f"{a}-save"] = "P"
    for slug, (_, a) in SKILLS.items():
        p, mark = check_prof(slug, a)
        values[slug] = ab[a] + p + bonuses(slug, "ability-checks", f"{a}-ability-checks")
        if mark:
            marks[slug] = mark
    p, _ = check_prof("initiative", "dexterity")
    values["initiative"] = ab["dexterity"] + p + bonuses("initiative")

    warnings = []
    if any(v.get("typeId") in STAT_ADJUSTMENTS and v.get("value") is not None
           for v in data.get("characterValues") or []):
        warnings.append("The sheet has manual adjustments on D&D Beyond, which I don't read. "
                        "Check the numbers against the sheet, and fix any with /character set.")
    return {"name": data.get("name") or "Unnamed", "level": level, "prof": prof,
            "scores": scores, "values": values, "marks": marks, "warnings": warnings}


# ---------------------------------------------------------------- storage

class Characters:
    """Each player's character, in data/characters.json, keyed by server and player.

    An entry holds what was worked out from D&D Beyond (if linked) and the GM's overrides, which win.
    Refreshing replaces the D&D Beyond part and keeps the overrides."""

    def __init__(self, path: Path):
        self.path = path
        self.map: dict[str, dict] = json.loads(path.read_text("utf-8")) if path.exists() else {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.map, indent=2), "utf-8")
        os.replace(tmp, self.path)

    def get(self, guild_id: int, user_id: int) -> dict | None:
        return self.map.get(f"{guild_id}:{user_id}")

    def all_in(self, guild_id: int) -> list[tuple[int, dict]]:
        prefix = f"{guild_id}:"
        return [(int(k[len(prefix):]), v) for k, v in self.map.items() if k.startswith(prefix)]

    def link(self, guild_id: int, user_id: int, ddb_id: int, computed: dict) -> dict:
        """Store a fetched character. Overrides survive only if it's the same D&D Beyond character."""
        old = self.get(guild_id, user_id) or {}
        keep = old.get("overrides", {}) if old.get("ddb_id") in (ddb_id, None) else {}
        entry = {"ddb_id": ddb_id, **computed, "overrides": keep,
                 "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.map[f"{guild_id}:{user_id}"] = entry
        self.save()
        return entry

    def set_override(self, guild_id: int, user_id: int, stat: str, value: int | None, name: str) -> dict:
        """Set (or with None, clear) one manual value. A player with no character gets a manual-only one."""
        entry = self.map.setdefault(f"{guild_id}:{user_id}", {"name": name, "values": {}, "overrides": {}})
        if value is None:
            entry["overrides"].pop(stat, None)
        else:
            entry["overrides"][stat] = value
        self.save()
        return entry

    def unlink(self, guild_id: int, user_id: int) -> dict | None:
        entry = self.map.pop(f"{guild_id}:{user_id}", None)
        if entry is not None:
            self.save()
        return entry


def roster(entries: list[tuple[int, dict]]) -> str:
    """/character list: each character and its player, sorted by character name. A D&D Beyond character linked
    to more than one player is marked, since only one of them is probably right."""
    if not entries:
        return "No characters yet. Use `/character link`, or `/character set` to type values in."
    players_of: dict[int, list[int]] = {}
    for uid, e in entries:
        if e.get("ddb_id"):
            players_of.setdefault(e["ddb_id"], []).append(uid)
    lines = []
    for uid, e in sorted(entries, key=lambda x: x[1].get("name", "").lower()):
        if e.get("ddb_id"):
            what = f"level {e.get('level', '?')}"
        else:
            what = "set by hand"
        hand = len(e.get("overrides", {}))
        extra = f", {hand} value{'s' if hand != 1 else ''} set by hand" if hand and e.get("ddb_id") else ""
        dup = len(players_of.get(e.get("ddb_id"), [])) > 1
        lines.append(f"{'⚠ ' if dup else ''}**{e.get('name', '?')}** ({what}{extra}) → <@{uid}>")
    text = "\n".join(lines)
    if any(len(v) > 1 for v in players_of.values()):
        text += ("\n\n⚠ The same character is linked to more than one player. "
                 "Remove the wrong link with `/character unlink`.")
    return text


def value_of(entry: dict, stat: str) -> int | None:
    """The modifier a roll uses: the override if there is one, else D&D Beyond's, else None."""
    if stat in entry.get("overrides", {}):
        return entry["overrides"][stat]
    return entry.get("values", {}).get(stat)


def parse_value(text: str) -> int | None:
    """What the GM typed for /character set: "+5", "-1", "3", or "clear" (None). ValueError if neither."""
    text = text.strip().lower()
    if text in ("clear", "reset", "none", "-"):
        return None
    if not re.fullmatch(r"[+-]?\d{1,2}", text):
        raise ValueError(f"`{text}` isn't a modifier. Type a number like `+5` or `-1`, or `clear`.")
    return int(text)


# ---------------------------------------------------------------- showing it

def signed(n: int | None) -> str:
    return "  ?" if n is None else f"{n:+3d}"


def sheet(entry: dict, player_name: str) -> str:
    """The table /character shows the GM: scores, saves, skills, initiative and passive Perception.
    ✱ marks a manual override. P, E and ½ show proficiency, expertise and half proficiency."""
    over, marks = entry.get("overrides", {}), entry.get("marks", {})

    def cell(stat: str, width: int) -> str:
        star = "✱" if stat in over else " "
        return f"{STATS[stat]:<{width}}{signed(value_of(entry, stat))}{star}{marks.get(stat, ''):<1}"

    if entry.get("ddb_id"):
        head = (f"**{entry['name']}** ({player_name}) · level {entry['level']} · proficiency +{entry['prof']}\n"
                f"<https://www.dndbeyond.com/characters/{entry['ddb_id']}>")
    else:
        head = f"**{entry['name']}** ({player_name}) · values set by hand, no D&D Beyond link"

    rows = []
    scores = entry.get("scores") or {}
    if scores:
        rows.append("  ".join(f"{SHORT[a]} {scores[a]:>2} ({ability_mod(scores[a]):+d})" for a in ABILITIES[:3]))
        rows.append("  ".join(f"{SHORT[a]} {scores[a]:>2} ({ability_mod(scores[a]):+d})" for a in ABILITIES[3:]))
        rows.append("")
    rows.append("Checks  " + " ".join(f"{SHORT[a]}{signed(value_of(entry, a))}{'✱' if a in over else ''}"
                                      for a in ABILITIES))
    rows.append("Saves   " + " ".join(f"{SHORT[a]}{signed(value_of(entry, a + '-save'))}"
                                      f"{'✱' if a + '-save' in over else ''}{marks.get(a + '-save', '')}"
                                      for a in ABILITIES))
    rows.append("")
    skills = list(SKILLS)
    half = (len(skills) + 1) // 2
    for left, right in zip(skills[:half], skills[half:] + [None]):
        rows.append(cell(left, 16) + ("   " + cell(right, 16) if right else ""))
    rows.append("")
    perception = value_of(entry, "perception")
    passive = "?" if perception is None else 10 + perception
    rows.append(f"Initiative{signed(value_of(entry, 'initiative'))}{'✱' if 'initiative' in over else ''}"
                f"   Passive Perception {passive}")

    legend = "-# ✱ set by hand · P proficient · E expertise · ½ half proficiency · ? not set"
    warnings = "".join(f"\n⚠ {w}" for w in entry.get("warnings", []))
    return f"{head}\n```\n" + "\n".join(rows) + f"\n```\n{legend}{warnings}"
