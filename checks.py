"""Ability checks.

quick_line() is /check: roll a skill with a character's modifier. The rest is the engine for checks with
success and failure text, written by the GM as part of a scene (planned): storage, the roll and the
messages. bot.py posts them and has the roll button. Nothing creates these checks until scenes exist.
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path

import dice
from character import STATS

MODES = {"player": "player rolls", "auto": "auto", "secret": "secret"}
SHOW_DC = {"hidden": "DC hidden", "after": "DC shown after", "before": "DC shown before"}
ROLLS = {"normal": "", "advantage": "advantage", "disadvantage": "disadvantage"}
TEXT_MAX = 1700         # each success or failure text, leaving room for the roll line in one message
PROMPT_MAX = 1000


class CheckStore:
    """Player-rolled checks waiting for a click, in data/checks.json so buttons work after a restart.
    A check is removed once it's rolled or cancelled."""

    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text("utf-8")) if path.exists() else {}
        self.next_id: int = data.get("next_id", 1)
        self.items: list[dict] = data.get("items", [])

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"next_id": self.next_id, "items": self.items}, indent=2), "utf-8")
        os.replace(tmp, self.path)

    def get(self, number: int) -> dict | None:
        return next((i for i in self.items if i["id"] == number), None)

    def add(self, item: dict) -> dict:
        item["id"] = self.next_id
        self.next_id += 1
        self.items.append(item)
        self.save()
        return item

    def remove(self, number: int) -> dict | None:
        item = self.get(number)
        if item:
            self.items.remove(item)
            self.save()
        return item


@dataclass
class Result:
    roll: dice.Roll
    success: bool
    line: str           # the roll line players see, e.g. "🎲 **Thorin** · Perception: 1d20 (12) + 5 = **17**"
    text: str           # the GM's success or failure text ("" if they left failure blank)


def describe(item: dict) -> str:
    """"Perception (secret, advantage), DC 15" for lists and reports."""
    extras = ", ".join(x for x in (MODES[item["mode"]], ROLLS[item["roll"]]) if x)
    return f"{STATS[item['skill']]} ({extras}), DC {item['dc']}"


def button_label(item: dict) -> str:
    dc = f" (DC {item['dc']})" if item["show_dc"] == "before" else ""
    return f"🎲 Roll {STATS[item['skill']]}{dc}"[:80]


def quick_line(name: str, skill: str, modifier: int, mode: str = "normal") -> str:
    """/check: roll a stat with a modifier. "🎲 **Darret** · Perception: 1d20 (12) + 4 = **16**"."""
    r = dice.roll(dice.check_expression(modifier, mode))
    extra = f" ({ROLLS[mode]})" if ROLLS[mode] else ""
    return f"🎲 **{name}** · {STATS[skill]}{extra}: {r.detail} = **{r.total}**"


def group_check(characters: list[tuple[str, int | None]], skill: str, mode: str = "normal") -> str:
    """/check everyone: roll each character, highest first. characters: (name, modifier or None).

    "🎲 **Perception**, everyone:" then one line per character. Those with no value come last."""
    rolled, missing = [], []
    for name, modifier in characters:
        if modifier is None:
            missing.append(name)
        else:
            rolled.append((dice.roll(dice.check_expression(modifier, mode)), name))
    rolled.sort(key=lambda x: -x[0].total)
    extra = f" ({ROLLS[mode]})" if ROLLS[mode] else ""
    lines = [f"🎲 **{STATS[skill]}**{extra}, everyone:"]
    lines += [f"**{r.total}** · {name}: {r.detail}" for r, name in rolled]
    if missing:
        lines.append(f"-# No {STATS[skill]} value: {', '.join(missing)}")
    return "\n".join(lines)


def resolve(item: dict, modifier: int, player_name: str) -> Result:
    """Roll the check. Success means the total meets or beats the DC (no automatic success on a 20)."""
    r = dice.roll(dice.check_expression(modifier, item["roll"]))
    success = r.total >= item["dc"]
    line = f"🎲 **{player_name}** · {STATS[item['skill']]}: {r.detail} = **{r.total}**"
    if item["show_dc"] != "hidden":
        line += f" vs DC {item['dc']}: {'success' if success else 'failure'}"
    return Result(r, success, line, item["success"] if success else item.get("failure", ""))


def player_message(item: dict, result: Result) -> str:
    """What's posted for players. Secret checks show only the text, so nobody can tell a check happened."""
    if item["mode"] == "secret":
        return result.text
    return "\n".join(x for x in (result.line, result.text) if x)


def gm_report(item: dict, result: Result, player_name: str, link: str | None) -> str:
    """The GM's DM: everything, including what players didn't see."""
    nat = {1: " (natural 20)", 2: " (natural 1)"}.get(result.roll.crit, "")
    outcome = "**success**" if result.success else "**failure**"
    head = (f"🎲 **{player_name}** · {describe(item)}: {result.roll.detail} = **{result.roll.total}**, "
            f"{outcome}{nat}.")
    if result.text:
        return f"{head}\nPosted: {short_preview(result.text)}" + (f"\n{link}" if link else "")
    return f"{head}\nNothing posted: there was no failure text."


def short_preview(text: str, n: int = 120) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= n else one_line[: n - 1] + "…"
