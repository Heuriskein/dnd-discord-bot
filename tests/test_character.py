"""Tests for characters: working out modifiers from D&D Beyond's JSON, storage and overrides, and /character.

tests/fixtures/ddb-5208137.json is a real (public) character, trimmed to the parts compute() reads.
The other cases build small made-up sheets in the same shape.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import bot as gmbot
import character as chars

FIXTURES = Path(__file__).parent / "fixtures"


def sheet_json(scores=(10, 10, 10, 10, 10, 10), level=1, inventory=(), character_values=(), **modifiers):
    """A minimal D&D Beyond character. modifiers: race=[...], class_=[...], item=[...] etc."""
    groups = {k: [] for k in ("race", "class", "background", "item", "feat", "condition")}
    for k, v in modifiers.items():
        groups[k.rstrip("_")] = v
    return {
        "name": "Test",
        "stats": [{"id": n, "value": v} for n, v in enumerate(scores, start=1)],
        "bonusStats": [{"id": n, "value": None} for n in range(1, 7)],
        "overrideStats": [{"id": n, "value": None} for n in range(1, 7)],
        "classes": [{"level": level}],
        "modifiers": groups,
        "inventory": list(inventory),
        "characterValues": list(character_values),
    }


def mod(type_, sub, value=None, **kw):
    return {"type": type_, "subType": sub, "value": value, **kw}


def item(def_id, type_id, equipped=True, attuned=False):
    return {"equipped": equipped, "isAttuned": attuned, "definition": {"id": def_id, "entityTypeId": type_id}}


class RealCharacterTests(unittest.TestCase):
    """Darret Steelbrow: Mountain Dwarf wizard 3. Base STR 6, DEX 11, CON 14, INT 18, WIS 18, CHA 14."""

    def setUp(self):
        data = json.loads((FIXTURES / "ddb-5208137.json").read_text("utf-8"))["data"]
        self.r = chars.compute(data)

    def test_scores_include_race_bonuses(self):
        self.assertEqual(self.r["scores"], {"strength": 8, "dexterity": 11, "constitution": 16,
                                            "intelligence": 18, "wisdom": 18, "charisma": 14})
        self.assertEqual((self.r["level"], self.r["prof"]), (3, 2))

    def test_saves(self):
        v = self.r["values"]
        self.assertEqual([v[f"{a}-save"] for a in chars.ABILITIES], [-1, 0, 3, 6, 6, 2])

    def test_skills(self):
        v, marks = self.r["values"], self.r["marks"]
        for slug in ("arcana", "history", "religion", "medicine"):
            self.assertEqual((v[slug], marks[slug]), (6, "P"), slug)
        self.assertEqual((v["perception"], v["athletics"], v["stealth"], v["initiative"]), (4, -1, 0, 0))

    def test_spell_names_and_notes_are_not_adjustments(self):
        self.assertEqual(self.r["warnings"], [])

    def test_sheet_fits_in_a_message(self):
        text = chars.sheet({**self.r, "ddb_id": 5208137, "overrides": {}}, "Player")
        self.assertLess(len(text), 2000)
        self.assertIn("Passive Perception 14", text)
        self.assertIn("```\n-#", text)


class ComputeTests(unittest.TestCase):
    def test_expertise_and_jack_of_all_trades(self):
        r = chars.compute(sheet_json(level=5, class_=[
            mod("expertise", "stealth"), mod("proficiency", "stealth"),
            mod("half-proficiency", "ability-checks")]))
        v, m = r["values"], r["marks"]
        self.assertEqual((v["stealth"], m["stealth"]), (6, "E"))      # prof +3, doubled
        self.assertEqual((v["arcana"], m["arcana"]), (1, "½"))         # half of +3, rounded down
        self.assertEqual(v["initiative"], 1)
        self.assertEqual(v["strength-save"], 0)                         # Jack of All Trades isn't for saves

    def test_set_score_and_override(self):
        data = sheet_json(scores=(10, 10, 10, 8, 10, 10), race=[mod("bonus", "intelligence-score", 1)],
                          item=[mod("set", "intelligence-score", 19, componentId=5, componentTypeId=77)],
                          inventory=[item(5, 77, attuned=True)])
        data["overrideStats"][0]["value"] = 20
        r = chars.compute(data)
        self.assertEqual((r["scores"]["intelligence"], r["scores"]["strength"]), (19, 20))

    def test_items_count_only_when_equipped_and_attuned(self):
        ring = mod("bonus", "saving-throws", 1, componentId=5, componentTypeId=77, requiresAttunement=True)
        cases = [([item(5, 77, attuned=True)], 1),
                 ([item(5, 77, attuned=False)], 0),
                 ([item(5, 77, equipped=False, attuned=True)], 0),
                 ([item(5, 99, attuned=True)], 0)]        # same id, different kind of item
        for inventory, expected in cases:
            with self.subTest(inventory=inventory):
                r = chars.compute(sheet_json(item=[ring], inventory=inventory))
                self.assertEqual(r["values"]["dexterity-save"], expected)

    def test_bonus_from_an_ability_modifier(self):
        r = chars.compute(sheet_json(scores=(10, 10, 10, 10, 16, 10),
                                     class_=[mod("bonus", "initiative", None, statId=5)]))
        self.assertEqual(r["values"]["initiative"], 3)

    def test_manual_skill_adjustment_warns(self):
        r = chars.compute(sheet_json(character_values=[{"typeId": 24, "value": 2, "valueId": "1"}]))
        self.assertEqual(len(r["warnings"]), 1)


class ParseTests(unittest.TestCase):
    def test_ddb_ids(self):
        for text in ["https://www.dndbeyond.com/characters/5208137", "dndbeyond.com/characters/5208137/AbCd",
                     "https://www.dndbeyond.com/profile/Someone/characters/5208137", " 5208137 ",
                     "https://ddb.ac/characters/5208137/xyz"]:
            self.assertEqual(chars.parse_ddb_id(text), 5208137, text)
        self.assertIsNone(chars.parse_ddb_id("https://example.com/characters/5"))

    def test_values(self):
        self.assertEqual([chars.parse_value(x) for x in ["+5", "-1", "3", "clear"]], [5, -1, 3, None])
        for bad in ["five", "+", "100", "1.5"]:
            with self.assertRaises(ValueError):
                chars.parse_value(bad)

    def test_stat_names(self):
        self.assertEqual(gmbot.stat_key("sleight-of-hand"), "sleight-of-hand")
        self.assertEqual(gmbot.stat_key("Sleight of Hand"), "sleight-of-hand")
        self.assertEqual(gmbot.stat_key("wisdom-save"), "wisdom-save")
        self.assertEqual(gmbot.stat_key("wis save"), "wisdom-save")
        self.assertEqual(gmbot.stat_key("WIS"), "wisdom")
        self.assertIsNone(gmbot.stat_key("luck"))


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "characters.json"
        self.store = chars.Characters(self.path)
        self.computed = chars.compute(sheet_json(scores=(10, 10, 10, 10, 14, 10)))

    def test_override_wins_and_survives_refresh(self):
        self.store.link(1, 2, 111, self.computed)
        self.store.set_override(1, 2, "perception", 7, "Thorin")
        entry = self.store.link(1, 2, 111, self.computed)               # refresh
        self.assertEqual(chars.value_of(entry, "perception"), 7)
        entry = self.store.set_override(1, 2, "perception", None, "Thorin")
        self.assertEqual(chars.value_of(entry, "perception"), 2)

    def test_new_character_drops_old_overrides(self):
        self.store.link(1, 2, 111, self.computed)
        self.store.set_override(1, 2, "perception", 7, "Thorin")
        entry = self.store.link(1, 2, 222, self.computed)
        self.assertEqual(entry["overrides"], {})

    def test_manual_only_then_linked_keeps_overrides(self):
        self.store.set_override(1, 2, "stealth", 5, "Thorin")
        self.assertIsNone(chars.value_of(self.store.get(1, 2), "perception"))
        entry = self.store.link(1, 2, 111, self.computed)
        self.assertEqual(chars.value_of(entry, "stealth"), 5)

    def test_saved_to_disk_per_server(self):
        self.store.link(1, 2, 111, self.computed)
        self.store.link(9, 2, 333, self.computed)
        again = chars.Characters(self.path)
        self.assertEqual(again.get(1, 2)["ddb_id"], 111)
        self.assertEqual([uid for uid, _ in again.all_in(9)], [2])

    def test_manual_only_sheet(self):
        entry = self.store.set_override(1, 2, "stealth", 5, "Thorin")
        text = chars.sheet(entry, "Thorin")
        self.assertIn("set by hand", text)
        self.assertIn("+5✱", text)


class RosterTests(unittest.TestCase):
    def test_lists_characters_and_flags_duplicates(self):
        nina = {"ddb_id": 5, "name": "Nina", "level": 1, "overrides": {}}
        text = chars.roster([(10, {"ddb_id": 6, "name": "vesk", "level": 2, "overrides": {"stealth": 3}}),
                             (11, dict(nina)), (12, dict(nina)),
                             (13, {"name": "Thorin", "values": {}, "overrides": {"perception": 4}})])
        lines = text.split("\n")
        self.assertEqual(lines[0], "⚠ **Nina** (level 1) → <@11>")
        self.assertEqual(lines[1], "⚠ **Nina** (level 1) → <@12>")
        self.assertEqual(lines[2], "**Thorin** (set by hand) → <@13>")
        self.assertEqual(lines[3], "**vesk** (level 2, 1 value set by hand) → <@10>")
        self.assertIn("linked to more than one player", text)

    def test_no_duplicates_no_warning(self):
        text = chars.roster([(10, {"ddb_id": 6, "name": "Vesk", "level": 2, "overrides": {}})])
        self.assertNotIn("⚠", text)

    def test_empty(self):
        self.assertIn("No characters yet", chars.roster([]))


class LinkCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(gmbot.bot, "characters", chars.Characters(Path(tmp.name) / "characters.json"))
        p.start()
        self.addCleanup(p.stop)
        self.data = json.loads((FIXTURES / "ddb-5208137.json").read_text("utf-8"))["data"]

    def interaction(self):
        i = MagicMock(guild_id=1)
        i.response = MagicMock(send_message=AsyncMock(), defer=AsyncMock())
        i.followup.send = AsyncMock()
        return i

    def player(self):
        return MagicMock(id=2, display_name="Thorin", mention="<@2>")

    async def test_link_shows_the_sheet(self):
        i = self.interaction()
        with patch.object(chars, "fetch_ddb", AsyncMock(return_value=self.data)) as fetch:
            await gmbot.character_link.callback(i, self.player(), "https://www.dndbeyond.com/characters/5208137")
        fetch.assert_awaited_once_with(5208137, gmbot.DDB_COBALT_SESSION)
        text = i.followup.send.call_args.args[0]
        self.assertIn("Darret Steelbrow", text)
        self.assertEqual(gmbot.bot.characters.get(1, 2)["ddb_id"], 5208137)

    async def test_link_failure_says_why(self):
        i = self.interaction()
        with patch.object(chars, "fetch_ddb", AsyncMock(side_effect=chars.FetchFailed("set it to Public"))):
            await gmbot.character_link.callback(i, self.player(), "5208137")
        self.assertIn("set it to Public", i.followup.send.call_args.args[0])
        self.assertIsNone(gmbot.bot.characters.get(1, 2))

    async def test_bad_link(self):
        i = self.interaction()
        await gmbot.character_link.callback(i, self.player(), "my character")
        self.assertIn("isn't a D&D Beyond character link", i.response.send_message.call_args.args[0])

    async def test_set_and_clear(self):
        i = self.interaction()
        await gmbot.character_set.callback(i, self.player(), "perception", "+7")
        self.assertIn("now +7", i.response.send_message.call_args.args[0])
        await gmbot.character_set.callback(i, self.player(), "perception", "clear")
        self.assertIn("not set", i.response.send_message.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
