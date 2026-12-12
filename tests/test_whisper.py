"""Tests for whisper delivery: each player's notes go into their own private thread.

Discord is faked with mocks, so these run offline and never touch the real data/ folder.
"""
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord

import bot as gmbot

GUILD_ID, PLAYER_ID, GM_ID, CHANNEL_ID, THREAD_ID = 1, 2, 3, 4, 5


def forbidden() -> discord.Forbidden:
    return discord.Forbidden(MagicMock(status=403, reason="Forbidden"),
                             {"code": 50007, "message": "Cannot send messages to this user"})


def not_found() -> discord.NotFound:
    return discord.NotFound(MagicMock(status=404, reason="Not Found"), {"code": 10003, "message": "Unknown"})


class WhisperTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        self.player = MagicMock(spec=discord.Member, id=PLAYER_ID, mention=f"<@{PLAYER_ID}>",
                                display_name="Thorin")
        self.player.send = AsyncMock()

        self.thread = MagicMock(spec=discord.Thread, id=THREAD_ID, mention=f"<#{THREAD_ID}>", archived=False)
        self.thread.send = AsyncMock()
        self.thread.add_user = AsyncMock()
        self.thread.edit = AsyncMock()

        self.channel = MagicMock(spec=discord.TextChannel, id=CHANNEL_ID, mention=f"<#{CHANNEL_ID}>")
        self.channel.create_thread = AsyncMock(return_value=self.thread)
        self.channel.permissions_for.return_value = MagicMock(view_channel=True)

        self.guild = MagicMock(spec=discord.Guild, id=GUILD_ID)
        self.guild.name = "The Table"
        self.guild.get_member.return_value = self.player
        self.guild.get_thread.return_value = None

        # A GMBot without running __init__, so it doesn't load data/ or need a Discord connection.
        self.bot = gmbot.GMBot.__new__(gmbot.GMBot)
        self.bot.note_threads = gmbot.NoteThreads(Path(tmp.name) / "note-threads.json")
        self.bot.get_guild = MagicMock(return_value=self.guild)
        self.bot.get_channel = MagicMock(return_value=self.channel)
        self.bot.fetch_channel = AsyncMock(side_effect=not_found())
        self.bot.log_whisper = AsyncMock(return_value=None)

    def item(self, content="The innkeeper is lying."):
        return {"kind": "whisper", "target_id": PLAYER_ID, "channel_id": CHANNEL_ID, "guild_id": GUILD_ID,
                "content": content, "files": [], "created_by": GM_ID}

    def sent_text(self, mock) -> str:
        return mock.await_args.args[0]

    async def test_first_note_makes_a_private_thread(self):
        report = await self.bot.send_whisper(self.item(), [])
        self.player.send.assert_not_awaited()                          # never by DM
        self.bot.log_whisper.assert_awaited_once()

        kwargs = self.channel.create_thread.await_args.kwargs
        self.assertEqual(kwargs["type"], discord.ChannelType.private_thread)
        self.assertFalse(kwargs["invitable"])
        self.thread.add_user.assert_any_await(self.player)
        self.assertEqual(self.sent_text(self.thread.send), "The innkeeper is lying.")    # nothing added
        intro = self.thread.send.await_args_list[0].args[0]           # first message pings them into it
        self.assertIn(f"<@{PLAYER_ID}>", intro)
        self.assertIn(f"<#{THREAD_ID}>", report)
        self.assertEqual(self.bot.note_threads.get(GUILD_ID, PLAYER_ID), THREAD_ID)

    async def test_second_note_reuses_the_thread(self):
        self.bot.note_threads.set(GUILD_ID, PLAYER_ID, THREAD_ID)
        self.guild.get_thread.return_value = self.thread
        self.thread.archived = True

        await self.bot.send_whisper(self.item(), [])
        self.channel.create_thread.assert_not_awaited()
        self.thread.edit.assert_awaited_once_with(archived=False)
        self.assertIn("The innkeeper is lying.", self.sent_text(self.thread.send))

    async def test_deleted_thread_is_replaced(self):
        self.bot.note_threads.set(GUILD_ID, PLAYER_ID, 999)     # not cached, and fetch says NotFound
        await self.bot.send_whisper(self.item(), [])
        self.channel.create_thread.assert_awaited_once()
        self.assertEqual(self.bot.note_threads.get(GUILD_ID, PLAYER_ID), THREAD_ID)

    async def test_notes_channel_setting_wins(self):
        notes = MagicMock(spec=discord.TextChannel, id=77)
        notes.create_thread = AsyncMock(return_value=self.thread)
        notes.permissions_for.return_value = MagicMock(view_channel=True)
        self.bot.get_channel.side_effect = lambda cid: notes if cid == 77 else self.channel
        with unittest.mock.patch.object(gmbot, "NOTES_CHANNEL_ID", 77):
            await self.bot.send_whisper(self.item(), [])
        notes.create_thread.assert_awaited_once()
        self.channel.create_thread.assert_not_awaited()

    async def test_thread_needs_a_text_channel(self):
        self.bot.get_channel.return_value = MagicMock(spec=discord.VoiceChannel)
        with self.assertRaisesRegex(gmbot.WhisperFailed, "text channel"):
            await self.bot.send_whisper(self.item(), [])

    async def test_command_in_a_thread_uses_its_parent(self):
        command_thread = MagicMock(spec=discord.Thread)
        command_thread.parent = self.channel        # (Mock's own "parent" keyword means something else)
        self.bot.get_channel.return_value = command_thread
        await self.bot.send_whisper(self.item(), [])
        self.channel.create_thread.assert_awaited_once()

    async def test_player_who_cannot_see_the_channel(self):
        self.channel.permissions_for.return_value = MagicMock(view_channel=False)
        with self.assertRaisesRegex(gmbot.WhisperFailed, "can't see"):
            await self.bot.send_whisper(self.item(), [])
        self.channel.create_thread.assert_not_awaited()

    async def test_bot_without_thread_permission(self):
        self.channel.create_thread.side_effect = forbidden()
        with self.assertRaisesRegex(gmbot.WhisperFailed, "Create Private Threads"):
            await self.bot.send_whisper(self.item(), [])

    async def test_player_left_the_server(self):
        self.guild.get_member.return_value = None
        self.guild.fetch_member = AsyncMock(side_effect=not_found())
        with self.assertRaisesRegex(gmbot.WhisperFailed, "isn't in the server"):
            await self.bot.send_whisper(self.item(), [])

    async def test_full_length_note_is_one_message(self):
        await self.bot.send_whisper(self.item("x" * gmbot.MAX_LEN), [])
        self.assertEqual(self.thread.send.await_count, 2)               # the intro, then the note

    async def test_log_copy_splits_header_from_a_long_note(self):
        channel = MagicMock()
        channel.send = AsyncMock()
        await gmbot.send_note(channel, "🤫 To Thorin", "x" * gmbot.MAX_LEN, [])
        self.assertEqual([c.args[0] for c in channel.send.await_args_list], ["🤫 To Thorin", "x" * gmbot.MAX_LEN])

    async def test_attachment_goes_with_the_note(self):
        await self.bot.send_whisper(self.item(), [("map.png", b"png-bytes")])
        files = self.thread.send.await_args.kwargs["files"]
        self.assertEqual([f.filename for f in files], ["map.png"])

    async def test_log_channel_problem_is_reported_to_the_gm(self):
        self.bot.log_whisper.return_value = "It wasn't copied to the log channel."
        report = await self.bot.send_whisper(self.item(), [])
        self.assertIn(f"posted in <#{THREAD_ID}>", report)
        self.assertIn("wasn't copied to the log channel", report)

    async def test_log_channel_without_access_explains_the_fix(self):
        del self.bot.log_whisper                         # use the real one
        channel = MagicMock()
        channel.send = AsyncMock(side_effect=discord.Forbidden(
            MagicMock(status=403, reason="Forbidden"), {"code": 50001, "message": "Missing Access"}))
        self.bot.get_channel.return_value = channel                  # the log channel
        self.bot.note_threads.set(GUILD_ID, PLAYER_ID, THREAD_ID)    # the notes thread already exists
        self.guild.get_thread.return_value = self.thread
        with unittest.mock.patch.object(gmbot, "GM_LOG_CHANNEL_ID", 42), self.assertLogs("gmbot", "WARNING"):
            report = await self.bot.send_whisper(self.item(), [])
        self.assertIn("View Channel", report)

    async def test_scheduled_whisper_shows_its_target(self):
        self.assertEqual(gmbot.target_of(self.item()), f"🤫 whisper to <@{PLAYER_ID}>")
        self.assertEqual(gmbot.target_of({"channel_id": CHANNEL_ID}), f"<#{CHANNEL_ID}>")



class ReportPrivatelyTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self, kind=discord.InteractionType.modal_submit, done=True):
        i = MagicMock(type=kind)
        i.response.is_done.return_value = done
        i.response.defer = AsyncMock()
        i.user.send = AsyncMock()
        i.followup.send = AsyncMock()
        i.delete_original_response = AsyncMock()
        return i

    async def test_slash_command_clears_its_thinking_message(self):
        i = self.interaction(discord.InteractionType.application_command, done=False)
        await gmbot.report_privately(i, "Cancelled #3.")
        i.response.defer.assert_awaited_once()
        i.user.send.assert_awaited_once_with("Cancelled #3.")
        i.delete_original_response.assert_awaited_once()

    async def test_form_leaves_nothing_to_delete(self):
        i = self.interaction()
        await gmbot.report_privately(i, "Posted.")
        i.delete_original_response.assert_not_awaited()

    async def test_report_goes_to_the_gms_dms(self):
        i = self.interaction()
        await gmbot.report_privately(i, "sent by DM")
        i.user.send.assert_awaited_once_with("sent by DM")
        i.followup.send.assert_not_awaited()

    async def test_falls_back_to_the_channel_if_gm_dms_are_closed(self):
        i = self.interaction()
        i.user.send.side_effect = forbidden()
        await gmbot.report_privately(i, "sent by DM")
        i.followup.send.assert_awaited_once_with("sent by DM", ephemeral=True)


if __name__ == "__main__":
    unittest.main()
