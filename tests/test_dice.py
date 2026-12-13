"""Tests for dice rolls (dice.py) and the /roll command. Rolls are made predictable by patching random."""
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot as gmbot
import dice


def fixed(*values):
    """Make d20 roll these values, in order. (Each die is random.randrange(sides) + 1.)"""
    it = iter(values)
    return patch("d20.expression.random.randrange", side_effect=lambda *a, **k: next(it) - 1)


class RollTests(unittest.TestCase):
    def test_simple(self):
        with fixed(14):
            r = dice.roll("1d20+5")
        self.assertEqual(r.total, 19)
        self.assertEqual(dice.roll_line(r), "🎲 1d20 (14) + 5 = **19**")

    def test_label(self):
        with fixed(14):
            r = dice.roll("1d20+5")
        self.assertEqual(dice.roll_line(r, "  Goblin   attack "), "🎲 **Goblin attack**: 1d20 (14) + 5 = **19**")

    def test_advantage_strikes_the_dropped_die(self):
        with fixed(7, 15):
            r = dice.roll("2d20kh1+3")
        self.assertEqual(r.total, 18)
        self.assertIn("~~7~~", r.detail)

    def test_crit_is_bold(self):
        with fixed(20):
            r = dice.roll("1d20")
        self.assertEqual(dice.roll_line(r), "🎲 1d20 (**20**) = **20**")

    def test_spaces_are_tidied(self):
        with fixed(3, 4):
            r = dice.roll("  2d6  + 1 ")
        self.assertEqual((r.expression, r.total), ("2d6 + 1", 8))

    def test_bad_dice(self):
        for bad in ["", "   ", "banana", "d20+", "1d0", "1001d6"]:
            with self.subTest(bad=bad), self.assertRaises(dice.BadDice):
                dice.roll(bad)

    def test_too_long_falls_back_to_total(self):
        r = dice.roll("1000d6")
        line = dice.roll_line(r, "Meteor swarm")
        self.assertLessEqual(len(line), dice.MAX_LEN)
        self.assertEqual(line, f"🎲 **Meteor swarm**: 1000d6 = **{r.total}**")


class RollCommandTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self, channel_id=10):
        i = MagicMock()
        i.response = MagicMock(send_message=AsyncMock(), defer=AsyncMock(), is_done=MagicMock(return_value=False))
        i.followup.send = AsyncMock()
        i.delete_original_response = AsyncMock()
        i.user.send = AsyncMock()
        i.type = discord.InteractionType.application_command
        i.channel_id = channel_id
        i.channel = self.channel(channel_id)
        return i

    def channel(self, channel_id):
        c = MagicMock(id=channel_id, mention=f"<#{channel_id}>")
        c.send = AsyncMock(return_value=MagicMock(jump_url="https://discord.com/x"))
        return c

    async def run_roll(self, i, *args, gm=True, **kw):
        with patch.object(gmbot, "cannot_post", return_value=None), \
                patch.object(gmbot, "is_gm", return_value=gm), fixed(14):
            await gmbot.roll.callback(i, *args, **kw)

    async def test_posts_in_this_channel_without_pings(self):
        i = self.interaction()
        await self.run_roll(i, "1d20+5", "@everyone look", secret=False)
        i.channel.send.assert_awaited_once()
        args, kw = i.channel.send.call_args
        self.assertEqual(args[0], "🎲 **@everyone look**: 1d20 (14) + 5 = **19**")
        self.assertFalse(kw["allowed_mentions"].everyone)
        i.delete_original_response.assert_awaited_once()
        i.user.send.assert_not_awaited()

    async def test_other_channel_tells_the_gm(self):
        i = self.interaction()
        other = self.channel(20)
        await self.run_roll(i, "1d20+5", secret=False, channel=other)
        other.send.assert_awaited_once()
        i.user.send.assert_awaited_once()
        self.assertIn("1d20 (14) + 5 = **19**", i.user.send.call_args.args[0])

    async def test_public_by_default(self):
        i = self.interaction()
        await self.run_roll(i, "1d20+5")
        i.channel.send.assert_awaited_once()
        self.assertEqual(i.channel.send.call_args.args[0], "🎲 1d20 (14) + 5 = **19**")

    async def test_secret_with_a_channel_says_why_nothing_was_posted(self):
        i = self.interaction()
        other = self.channel(20)
        await self.run_roll(i, "1d20+5", secret=True, channel=other)
        other.send.assert_not_awaited()
        text = i.response.send_message.call_args.args[0]
        self.assertIn("wasn't posted in <#20>", text)

    async def test_bad_dice_answers_only_the_gm(self):
        i = self.interaction()
        await self.run_roll(i, "banana")
        i.channel.send.assert_not_awaited()
        self.assertTrue(i.response.send_message.call_args.kwargs["ephemeral"])


    # ---- players

    async def test_player_rolls_are_public_replies(self):
        i = self.interaction()
        await self.run_roll(i, "1d20+5", "Stealth", gm=False)
        i.channel.send.assert_not_awaited()        # a reply to their command, so Discord shows who rolled
        args, kw = i.response.send_message.call_args
        self.assertEqual(args[0], "🎲 **Stealth**: 1d20 (14) + 5 = **19**")
        self.assertFalse(kw["ephemeral"])
        self.assertFalse(kw["allowed_mentions"].everyone)

    async def test_player_can_roll_secretly(self):
        i = self.interaction()
        await self.run_roll(i, "1d20+5", secret=True, gm=False)
        self.assertTrue(i.response.send_message.call_args.kwargs["ephemeral"])

    async def test_player_cannot_pick_a_channel(self):
        i = self.interaction()
        other = self.channel(20)
        await self.run_roll(i, "1d20+5", channel=other, gm=False)
        other.send.assert_not_awaited()
        args, kw = i.response.send_message.call_args
        self.assertIn("channel you type", args[0])
        self.assertTrue(kw["ephemeral"])


class WhoIsGMTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self, user_id=1, manage_guild=False, command="roll"):
        i = MagicMock()
        i.user.id = user_id
        i.user.guild_permissions.manage_guild = manage_guild
        i.data = {"name": command}
        i.type = discord.InteractionType.application_command
        i.response.send_message = AsyncMock()
        return i

    def test_manage_server_without_a_list(self):
        with patch.object(gmbot, "ALLOWED_USERS", set()):
            self.assertTrue(gmbot.is_gm(self.interaction(manage_guild=True)))
            self.assertFalse(gmbot.is_gm(self.interaction(manage_guild=False)))

    def test_the_list_decides_when_set(self):
        with patch.object(gmbot, "ALLOWED_USERS", {1}):
            self.assertTrue(gmbot.is_gm(self.interaction(user_id=1)))
            self.assertFalse(gmbot.is_gm(self.interaction(user_id=2, manage_guild=True)))

    async def test_roll_gets_past_the_allowed_list(self):
        tree = gmbot.bot.tree
        with patch.object(gmbot, "ALLOWED_USERS", {1}):
            self.assertTrue(await tree.interaction_check(self.interaction(user_id=2, command="roll")))
            self.assertTrue(await tree.interaction_check(self.interaction(user_id=2, command="check")))
            self.assertFalse(await tree.interaction_check(self.interaction(user_id=2, command="say")))


if __name__ == "__main__":
    unittest.main()
