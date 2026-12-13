"""Tests for checks: /check (a quick roll of a character's skill), and the engine scenes will use for checks
with success and failure text: the roll and messages (checks.py), posting and the roll button (bot.py).

Dice are fixed by patching random, and Discord is faked with mocks.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot as gmbot
import character as chars
import checks
from tests.test_dice import fixed

GUILD, PLAYER, GM, CHANNEL = 1, 2, 3, 4


def check_item(**kw):
    item = {"guild_id": GUILD, "player_id": PLAYER, "skill": "perception", "dc": 15, "mode": "auto",
            "show_dc": "hidden", "roll": "normal", "where": "channel", "created_by": GM,
            "prompt": "", "success": "You spot a trapdoor.", "failure": "Nothing but dust."}
    item.update(kw)
    return item


class ResolveTests(unittest.TestCase):
    def roll(self, die, modifier=5, **kw):
        item = check_item(**kw)
        with fixed(*die):
            return item, checks.resolve(item, modifier, "Thorin")

    def test_success_meets_the_dc(self):
        item, r = self.roll([10])
        self.assertTrue(r.success)
        self.assertEqual(r.line, "🎲 **Thorin** · Perception: 1d20 (10) + 5 = **15**")
        self.assertEqual(checks.player_message(item, r), "🎲 **Thorin** · Perception: 1d20 (10) + 5 = **15**\n"
                                                          "You spot a trapdoor.")

    def test_failure(self):
        item, r = self.roll([9])
        self.assertFalse(r.success)
        self.assertEqual(r.text, "Nothing but dust.")

    def test_natural_20_is_not_an_automatic_success(self):
        item, r = self.roll([20], modifier=-10, dc=15)
        self.assertFalse(r.success)
        self.assertIn("(natural 20)", checks.gm_report(item, r, "Thorin", None))

    def test_dc_shown(self):
        for show in ("after", "before"):
            with self.subTest(show=show):
                _, r = self.roll([12], show_dc=show)
                self.assertTrue(r.line.endswith("= **17** vs DC 15: success"))

    def test_secret_shows_only_the_text(self):
        item, r = self.roll([12], mode="secret")
        self.assertEqual(checks.player_message(item, r), "You spot a trapdoor.")
        item, r = self.roll([2], mode="secret", failure="")
        self.assertEqual(checks.player_message(item, r), "")
        self.assertIn("Nothing posted", checks.gm_report(item, r, "Thorin", None))

    def test_blank_failure_still_shows_the_roll(self):
        item, r = self.roll([2], failure="")
        self.assertEqual(checks.player_message(item, r), r.line)

    def test_advantage_and_disadvantage(self):
        _, r = self.roll([4, 15], roll="advantage")
        self.assertEqual(r.roll.total, 20)
        _, r = self.roll([4, 15], roll="disadvantage")
        self.assertEqual(r.roll.total, 9)

    def test_zero_modifier(self):
        _, r = self.roll([12], modifier=0)
        self.assertEqual(r.line, "🎲 **Thorin** · Perception: 1d20 (12) = **12**")

    def test_report_has_everything(self):
        item, r = self.roll([12, 3], mode="secret", roll="advantage")
        report = checks.gm_report(item, r, "Thorin", "https://link")
        self.assertIn("Perception (secret, advantage), DC 15", report)
        self.assertIn("**success**", report)
        self.assertIn("https://link", report)

    def test_button_label(self):
        self.assertEqual(checks.button_label(check_item()), "🎲 Roll Perception")
        self.assertEqual(checks.button_label(check_item(show_dc="before")), "🎲 Roll Perception (DC 15)")


class StoreTests(unittest.TestCase):
    def test_saved_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "checks.json"
            store = checks.CheckStore(path)
            a, b = store.add(check_item()), store.add(check_item())
            self.assertEqual((a["id"], b["id"]), (1, 2))
            store.remove(1)
            again = checks.CheckStore(path)
            self.assertEqual([i["id"] for i in again.items], [2])
            self.assertEqual(again.add(check_item())["id"], 3)


class BotCheckTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.characters = chars.Characters(Path(tmp.name) / "characters.json")
        self.characters.set_override(GUILD, PLAYER, "perception", 5, "Thorin")
        self.store = checks.CheckStore(Path(tmp.name) / "checks.json")
        self.member = MagicMock(id=PLAYER, display_name="Thorin", mention=f"<@{PLAYER}>")
        guild = MagicMock(id=GUILD)
        guild.get_member.return_value = self.member
        b = gmbot.bot
        for name, value in [("characters", self.characters), ("checks", self.store),
                            ("get_guild", MagicMock(return_value=guild)), ("tell_gm", AsyncMock()),
                            ("rolling", set())]:
            p = patch.object(b, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(gmbot, "GM_LOG_CHANNEL_ID", 0)
        p.start()
        self.addCleanup(p.stop)
        self.channel = MagicMock(id=CHANNEL)
        self.channel.send = AsyncMock(return_value=MagicMock(id=99, jump_url="https://discord.com/msg"))

    async def test_auto_posts_and_reports(self):
        with fixed(12):
            report = await gmbot.bot.resolve_check(check_item(), self.channel)
        text = self.channel.send.call_args.args[0]
        self.assertIn("= **17**", text)
        self.assertIn("You spot a trapdoor.", text)
        self.assertIn("**success**", report)

    async def test_override_is_used(self):
        self.characters.set_override(GUILD, PLAYER, "perception", -3, "Thorin")
        with fixed(12):
            await gmbot.bot.resolve_check(check_item(), self.channel)
        self.assertIn("= **9**", self.channel.send.call_args.args[0])

    async def test_secret_with_blank_failure_posts_nothing(self):
        with fixed(2):
            report = await gmbot.bot.resolve_check(check_item(mode="secret", failure=""), self.channel)
        self.channel.send.assert_not_awaited()
        self.assertIn("Nothing posted", report)

    async def test_missing_value_fails_clearly(self):
        with self.assertRaises(gmbot.CheckFailed) as e:
            await gmbot.bot.resolve_check(check_item(skill="stealth"), self.channel)
        self.assertIn("no Stealth value", str(e.exception))

    async def test_player_prompt_is_stored_with_its_message(self):
        report = await gmbot.bot.post_check_prompt(self.member, check_item(mode="player"), self.channel)
        args, kw = self.channel.send.call_args
        self.assertEqual(args[0], f"<@{PLAYER}> Make a Perception check.")
        self.assertEqual(kw["view"].children[0].item.custom_id, "check:1")
        item = self.store.get(1)
        self.assertEqual((item["channel_id"], item["message_id"]), (CHANNEL, 99))
        self.assertIn("Check **#1**", report)

    # ---- the button

    def click(self, user_id):
        i = MagicMock()
        i.user.id = user_id
        i.client = gmbot.bot
        i.channel = self.channel
        i.response = MagicMock(send_message=AsyncMock(), edit_message=AsyncMock())
        i.followup.send = AsyncMock()
        return i

    def waiting(self):
        return self.store.add(check_item(mode="player", channel_id=CHANNEL, message_id=50))

    async def test_player_clicks_and_rolls(self):
        item = self.waiting()
        i = self.click(PLAYER)
        with patch.object(gmbot, "is_gm", return_value=False), fixed(12):
            await gmbot.CheckButton(item["id"]).callback(i)
        i.response.edit_message.assert_awaited_once()
        kw = self.channel.send.call_args.kwargs
        self.assertEqual(kw["reference"].message_id, 50)          # a reply to the prompt
        self.assertIsNone(self.store.get(item["id"]))
        gmbot.bot.tell_gm.assert_awaited_once()

    async def test_without_read_message_history_it_posts_plainly(self):
        item = self.waiting()
        self.channel.permissions_for.return_value.read_message_history = False
        with patch.object(gmbot, "is_gm", return_value=False), fixed(12):
            await gmbot.CheckButton(item["id"]).callback(self.click(PLAYER))
        self.assertIsNone(self.channel.send.call_args.kwargs["reference"])

    async def test_someone_else_cannot_click(self):
        item = self.waiting()
        i = self.click(77)
        with patch.object(gmbot, "is_gm", return_value=False):
            await gmbot.CheckButton(item["id"]).callback(i)
        self.assertIn("This roll is for", i.response.send_message.call_args.args[0])
        self.channel.send.assert_not_awaited()
        self.assertIsNotNone(self.store.get(item["id"]))

    async def test_gm_can_click_for_them(self):
        item = self.waiting()
        with patch.object(gmbot, "is_gm", return_value=True), fixed(12):
            await gmbot.CheckButton(item["id"]).callback(self.click(GM))
        self.channel.send.assert_awaited_once()

    async def test_second_click_does_nothing(self):
        item = self.waiting()
        with patch.object(gmbot, "is_gm", return_value=False), fixed(12):
            await gmbot.CheckButton(item["id"]).callback(self.click(PLAYER))
            i = self.click(PLAYER)
            await gmbot.CheckButton(item["id"]).callback(i)
        self.assertEqual(self.channel.send.await_count, 1)
        self.assertIn("already been rolled", i.response.send_message.call_args.args[0])

    async def test_failed_roll_tells_the_gm_and_keeps_the_check(self):
        item = self.store.add(check_item(mode="player", skill="stealth", channel_id=CHANNEL, message_id=50))
        i = self.click(PLAYER)
        with patch.object(gmbot, "is_gm", return_value=False), \
                patch.object(gmbot.bot, "set_check_button", AsyncMock()) as button:
            await gmbot.CheckButton(item["id"]).callback(i)
        self.assertIn("couldn't be rolled", gmbot.bot.tell_gm.call_args.args[1])
        button.assert_awaited_once()                                  # the button is put back
        self.assertIsNotNone(self.store.get(item["id"]))

    # ---- /check <skill> [player]

    def command(self, user_id):
        i = MagicMock(guild_id=GUILD, channel_id=CHANNEL)
        i.user.id = user_id
        i.response = MagicMock(send_message=AsyncMock(), defer=AsyncMock())
        i.channel = self.channel
        i.delete_original_response = AsyncMock()
        return i

    async def quick(self, i, *args, gm, **kw):
        with patch.object(gmbot, "is_gm", return_value=gm), patch.object(gmbot, "cannot_post", return_value=None), \
                fixed(12):
            await gmbot.quick_check.callback(i, *args, **kw)

    async def test_player_checks_their_own_character_publicly(self):
        i = self.command(PLAYER)
        await self.quick(i, "Perception", gm=False)
        args, kw = i.response.send_message.call_args
        self.assertEqual(args[0], "🎲 **Thorin** · Perception: 1d20 (12) + 5 = **17**")
        self.assertFalse(kw["ephemeral"])

    async def test_player_can_check_secretly_with_advantage(self):
        i = self.command(PLAYER)
        with patch.object(gmbot, "is_gm", return_value=False), fixed(12, 3):
            await gmbot.quick_check.callback(i, "perception", roll="advantage", secret=True)
        args, kw = i.response.send_message.call_args
        self.assertIn("Perception (advantage): 2d20kh1", args[0])
        self.assertTrue(kw["ephemeral"])

    async def test_gm_checks_for_a_player_publicly_by_default(self):
        i = self.command(GM)
        await self.quick(i, "Perception", self.member, gm=True)
        self.assertIn("= **17**", self.channel.send.call_args.args[0])

    async def test_gm_can_check_secretly(self):
        i = self.command(GM)
        await self.quick(i, "Perception", self.member, secret=True, gm=True)
        args, kw = i.response.send_message.call_args
        self.assertIn("= **17**", args[0])
        self.assertTrue(kw["ephemeral"])

    async def test_gm_public_check_is_posted_as_the_bot(self):
        i = self.command(GM)
        await self.quick(i, "Perception", self.member, secret=False, gm=True)
        self.assertIn("= **17**", self.channel.send.call_args.args[0])

    async def test_player_cannot_roll_for_someone_else(self):
        i = self.command(77)
        await self.quick(i, "Perception", self.member, gm=False)
        self.assertIn("only roll for your own", i.response.send_message.call_args.args[0])

    async def test_no_character(self):
        cases = [(77, False, None, "Ask the GM to link it"),
                 (GM, True, None, "Pick a `player`"),
                 (GM, True, "member", "no Stealth value")]
        for user, gm, player, expected in cases:
            with self.subTest(expected=expected):
                i = self.command(user)
                skill = "Stealth" if player else "Perception"
                await self.quick(i, skill, self.member if player else None, gm=gm)
                self.assertIn(expected, i.response.send_message.call_args.args[0])
                self.assertTrue(i.response.send_message.call_args.kwargs["ephemeral"])

    async def test_everyone_highest_first_once_per_character(self):
        self.characters.set_override(GUILD, 20, "perception", 0, "Nina")
        self.characters.link(GUILD, 21, 555, {"name": "Vesk", "values": {"perception": 3}})
        self.characters.link(GUILD, 22, 555, {"name": "Vesk", "values": {"perception": 3}})   # linked twice
        self.characters.set_override(GUILD, 23, "stealth", 2, "Pip")                         # no Perception
        i = self.command(GM)
        with patch.object(gmbot, "is_gm", return_value=True), fixed(10, 18, 4):
            await gmbot.quick_check.callback(i, "Perception", secret=True, everyone="party")
        args, kw = i.response.send_message.call_args
        self.assertTrue(kw["ephemeral"])
        # rolled in name order (Nina 10, Pip has no value so is left out, Thorin 18, Vesk 4), highest first,
        # with no header, so it reads like separate rolls
        self.assertEqual(args[0].split("\n"), ["🎲 **Thorin** · Perception: 1d20 (18) + 5 = **23**",
                                               "🎲 **Nina** · Perception: 1d20 (10) = **10**",
                                               "🎲 **Vesk** · Perception: 1d20 (4) + 3 = **7**"])

    async def test_everyone_is_gm_only(self):
        i = self.command(PLAYER)
        await self.quick(i, "Perception", everyone="party", gm=False)
        self.assertIn("Only the GM", i.response.send_message.call_args.args[0])

    def three_more(self):
        self.characters.set_override(GUILD, 20, "perception", 0, "Nina")
        self.characters.set_override(GUILD, 21, "perception", 3, "Vesk")
        self.characters.set_override(GUILD, 23, "perception", 1, "Pip")

    async def test_everyone_here_in_a_thread_is_its_members(self):
        self.three_more()
        i = self.command(GM)
        i.channel = MagicMock(spec=discord.Thread, id=CHANNEL)
        i.channel.fetch_members = AsyncMock(return_value=[MagicMock(id=x) for x in (GM, PLAYER, 21)])
        with patch.object(gmbot, "is_gm", return_value=True), fixed(10, 4):
            await gmbot.quick_check.callback(i, "Perception", secret=True, everyone="here")
        lines = i.response.send_message.call_args.args[0].split("\n")
        self.assertEqual(lines, ["🎲 **Thorin** · Perception: 1d20 (10) + 5 = **15**",
                                 "🎲 **Vesk** · Perception: 1d20 (4) + 3 = **7**"])

    async def test_everyone_here_in_a_channel_is_who_can_see_it(self):
        self.three_more()
        i = self.command(GM)
        i.guild.get_member.side_effect = lambda uid: MagicMock(id=uid)
        i.channel.permissions_for.side_effect = lambda m: MagicMock(view_channel=m.id in (20, 23))
        with patch.object(gmbot, "is_gm", return_value=True), fixed(10, 4):
            await gmbot.quick_check.callback(i, "Perception", secret=True, everyone="here")
        lines = i.response.send_message.call_args.args[0].split("\n")
        self.assertEqual(lines, ["🎲 **Nina** · Perception: 1d20 (10) = **10**",
                                 "🎲 **Pip** · Perception: 1d20 (4) + 1 = **5**"])

    async def test_everyone_here_with_no_characters(self):
        i = self.command(GM)
        i.channel = MagicMock(spec=discord.Thread, id=CHANNEL)
        i.channel.fetch_members = AsyncMock(return_value=[MagicMock(id=GM)])
        await self.quick(i, "Perception", everyone="here", gm=True)
        self.assertIn("Nobody in this channel", i.response.send_message.call_args.args[0])
        self.assertTrue(i.response.send_message.call_args.kwargs["ephemeral"])

    async def test_several_players_by_name(self):
        self.three_more()
        i = self.command(GM)
        nobody = MagicMock(id=99, display_name="Gus")
        with patch.object(gmbot, "is_gm", return_value=True), fixed(10, 4):
            await gmbot.quick_check.callback(i, "Perception", self.member, secret=True, player2=MagicMock(id=23),
                                             player3=nobody, player4=self.member)
        lines = i.response.send_message.call_args.args[0].split("\n")
        # Thorin named twice is rolled once, Gus has no character so is left out; rolled in name order
        # (Pip 10, Thorin 4)
        self.assertEqual(lines, ["🎲 **Pip** · Perception: 1d20 (10) + 1 = **11**",
                                 "🎲 **Thorin** · Perception: 1d20 (4) + 5 = **9**"])

    async def test_several_players_is_gm_only_and_not_with_everyone(self):
        i = self.command(PLAYER)
        await self.quick(i, "Perception", self.member, player2=MagicMock(id=23), gm=False)
        self.assertIn("Only the GM", i.response.send_message.call_args.args[0])
        i = self.command(GM)
        await self.quick(i, "Perception", player2=self.member, everyone="here", gm=True)
        self.assertIn("not both", i.response.send_message.call_args.args[0])

    # ---- by character name

    async def test_gm_checks_a_character_by_name(self):
        self.three_more()
        i = self.command(GM)
        await self.quick(i, "Perception", character="vesk", gm=True)
        self.assertEqual(self.channel.send.call_args.args[0], "🎲 **Vesk** · Perception: 1d20 (12) + 3 = **15**")

    async def test_only_the_whole_name_matches(self):
        self.characters.set_override(GUILD, 20, "perception", 3, "Nina Wildbranch")
        i = self.command(GM)
        await self.quick(i, "Perception", character="nina  WILDBRANCH", gm=True)
        self.assertIn("**Nina Wildbranch**", self.channel.send.call_args.args[0])
        i = self.command(GM)
        await self.quick(i, "Perception", character="Wild", gm=True)
        self.assertIn("Nobody has a character called `Wild`", i.response.send_message.call_args.args[0])
        i = self.command(GM)
        await self.quick(i, "Perception", character="Bob", gm=True)
        self.assertIn("Nobody has a character called `Bob`", i.response.send_message.call_args.args[0])

    async def test_players_and_characters_mixed(self):
        self.three_more()
        i = self.command(GM)
        with patch.object(gmbot, "is_gm", return_value=True), fixed(10, 4, 7):
            await gmbot.quick_check.callback(i, "Perception", self.member, character="Pip", character2="Thorin",
                                             character3="Nina", secret=True)
        # Thorin by player and by name is rolled once; rolled in name order (Nina 10, Pip 4, Thorin 7)
        self.assertEqual(i.response.send_message.call_args.args[0].split("\n"),
                         ["🎲 **Thorin** · Perception: 1d20 (7) + 5 = **12**",
                          "🎲 **Nina** · Perception: 1d20 (10) = **10**",
                          "🎲 **Pip** · Perception: 1d20 (4) + 1 = **5**"])

    async def test_character_with_no_value(self):
        self.characters.set_override(GUILD, 23, "stealth", 2, "Pip")
        i = self.command(GM)
        await self.quick(i, "Perception", character="Pip", gm=True)
        self.assertIn("**Pip** has no Perception value", i.response.send_message.call_args.args[0])

    async def test_player_may_name_only_their_own_character(self):
        self.three_more()
        i = self.command(PLAYER)
        await self.quick(i, "Perception", character="Thorin", gm=False)
        self.assertIn("**Thorin**", i.response.send_message.call_args.args[0])
        i = self.command(PLAYER)
        await self.quick(i, "Perception", character="Vesk", gm=False)
        self.assertIn("only roll for your own", i.response.send_message.call_args.args[0])

    async def test_character_autocomplete(self):
        self.three_more()
        i = self.command(GM)
        with patch.object(gmbot, "is_gm", return_value=True):
            names = [c.name for c in await gmbot.character_autocomplete(i, "i")]
        self.assertEqual(names, ["Nina", "Pip", "Thorin"])
        i = self.command(PLAYER)
        with patch.object(gmbot, "is_gm", return_value=False):
            names = [c.name for c in await gmbot.character_autocomplete(i, "")]
        self.assertEqual(names, ["Thorin"])

    async def test_unknown_skill(self):
        i = self.command(PLAYER)
        await self.quick(i, "Luck", gm=False)
        self.assertIn("I don't know `Luck`", i.response.send_message.call_args.args[0])

if __name__ == "__main__":
    unittest.main()
