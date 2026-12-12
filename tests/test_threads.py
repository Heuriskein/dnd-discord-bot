"""Tests for /thread: private side threads for some players and the GM. Discord is faked with mocks."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import bot as gmbot

GUILD, GM, PLAYER, PARENT, THREAD, BOT = 1, 2, 3, 4, 5, 6


def not_found() -> discord.NotFound:
    return discord.NotFound(MagicMock(status=404, reason="Not Found"), {"code": 10003, "message": "Unknown"})


class ThreadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = gmbot.PrivateThreads(Path(tmp.name) / "threads.json")
        for target, name, value in [(gmbot.bot, "threads", self.store),
                                    (gmbot.bot, "fetch_channel", AsyncMock(side_effect=not_found())),
                                    (gmbot, "report_privately", AsyncMock())]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(type(gmbot.bot), "user", MagicMock(id=BOT))
        p.start()
        self.addCleanup(p.stop)

        self.thread = MagicMock(spec=discord.Thread, id=THREAD, mention=f"<#{THREAD}>", archived=False, locked=False)
        for name in ("send", "edit", "add_user", "remove_user", "fetch_members"):
            setattr(self.thread, name, AsyncMock())
        self.parent = MagicMock(spec=discord.TextChannel, id=PARENT, mention=f"<#{PARENT}>")
        self.parent.create_thread = AsyncMock(return_value=self.thread)
        self.parent.permissions_for.return_value = MagicMock(view_channel=True, create_private_threads=True,
                                                             send_messages_in_threads=True, manage_threads=True)
        self.thread.parent = self.parent
        self.player = MagicMock(id=PLAYER, mention=f"<@{PLAYER}>", bot=False)

    def interaction(self, channel=None):
        i = MagicMock(guild_id=GUILD)
        i.user.id = GM
        i.channel = channel if channel is not None else self.parent
        i.guild.get_thread.side_effect = lambda tid: self.thread if tid == THREAD and self.store.get(THREAD) else None
        i.response = MagicMock(send_message=AsyncMock(), defer=AsyncMock(), is_done=MagicMock(return_value=False))
        i.followup.send = AsyncMock()
        return i

    def known(self, name="Thorin's dreams"):
        self.store.add(THREAD, {"name": name, "guild_id": GUILD, "parent_id": PARENT, "created_by": GM,
                                "created_at": "2026-12-12T00:00:00+00:00"})

    def told(self, i) -> str:
        """What the GM was told: a private reply, or the DM confirmation."""
        if i.response.send_message.await_count:
            return i.response.send_message.call_args.args[0]
        if i.followup.send.await_count:
            return i.followup.send.call_args.args[0]
        return gmbot.report_privately.call_args.args[1]

    # ---- new

    async def test_new_makes_a_private_thread_with_gm_and_player(self):
        i = self.interaction()
        with patch.object(gmbot, "note_parent", return_value=self.parent):
            await gmbot.thread_new.callback(i, "Thorin's dreams", self.player)
        kw = self.parent.create_thread.call_args.kwargs
        self.assertEqual(kw["type"], discord.ChannelType.private_thread)
        self.assertFalse(kw["invitable"])
        added = [c.args[0] for c in self.thread.add_user.call_args_list]
        self.assertEqual([added[0].id, added[1].id], [GM, PLAYER])
        self.assertIn(f"<@{PLAYER}>", self.thread.send.call_args.args[0])
        self.assertEqual(self.store.get(THREAD)["name"], "Thorin's dreams")
        self.assertIn("Made the private thread", self.told(i))

    async def test_new_refuses_a_player_who_cannot_see_the_channel(self):
        self.parent.permissions_for.return_value.view_channel = False
        i = self.interaction()
        with patch.object(gmbot, "note_parent", return_value=self.parent):
            await gmbot.thread_new.callback(i, "Secret", self.player)
        self.parent.create_thread.assert_not_awaited()
        self.assertIn("can't see", self.told(i))

    async def test_new_needs_a_text_channel(self):
        i = self.interaction()
        with patch.object(gmbot, "note_parent", return_value=None):
            await gmbot.thread_new.callback(i, "Secret", self.player)
        self.assertIn("go under a text channel", self.told(i))

    # ---- picking the thread

    async def test_add_inside_the_thread(self):
        self.known()
        self.thread.archived = True
        i = self.interaction(channel=self.thread)
        await gmbot.thread_add.callback(i, self.player)
        self.thread.edit.assert_awaited_once_with(archived=False)      # unarchived first
        self.thread.add_user.assert_awaited_once_with(self.player)
        self.assertIn("Added", self.told(i))

    async def test_add_by_picking_the_thread(self):
        self.known()
        i = self.interaction()
        await gmbot.thread_add.callback(i, self.player, str(THREAD))
        self.thread.add_user.assert_awaited_once_with(self.player)

    async def test_outside_a_thread_without_picking_one(self):
        i = self.interaction()
        await gmbot.thread_add.callback(i, self.player)
        self.assertIn("Type this in the private thread", self.told(i))

    async def test_deleted_thread_is_forgotten(self):
        self.store.add(99, {"name": "Gone", "guild_id": GUILD, "parent_id": PARENT, "created_by": GM,
                            "created_at": "x"})
        i = self.interaction()
        await gmbot.thread_remove.callback(i, self.player, "99")
        self.assertIn("deleted in Discord", self.told(i))
        self.assertIsNone(self.store.get(99))

    async def test_add_refuses_a_player_who_cannot_see_the_channel(self):
        self.known()
        self.parent.permissions_for.return_value.view_channel = False
        i = self.interaction(channel=self.thread)
        await gmbot.thread_add.callback(i, self.player)
        self.thread.add_user.assert_not_awaited()
        self.assertIn("can't see", self.told(i))

    # ---- remove, close, reopen

    async def test_remove(self):
        self.known()
        i = self.interaction(channel=self.thread)
        await gmbot.thread_remove.callback(i, self.player)
        self.thread.remove_user.assert_awaited_once_with(self.player)

    async def test_close_says_so_then_archives_and_locks(self):
        self.known()
        i = self.interaction(channel=self.thread)
        await gmbot.thread_close.callback(i)
        self.assertIn("closed", self.thread.send.call_args.args[0])
        self.thread.edit.assert_awaited_once_with(archived=True, locked=True)

    async def test_reopen(self):
        self.known()
        self.thread.archived = self.thread.locked = True
        i = self.interaction()
        await gmbot.thread_reopen.callback(i, str(THREAD))
        self.thread.edit.assert_awaited_once_with(archived=False, locked=False)

    async def test_discord_error_after_answering(self):
        self.known()
        self.thread.remove_user.side_effect = discord.Forbidden(MagicMock(status=403, reason="Forbidden"),
                                                                {"code": 50013, "message": "Missing Permissions"})
        i = self.interaction(channel=self.thread)
        i.response.is_done.return_value = True                          # it had deferred
        await gmbot.thread_remove.callback(i, self.player)
        self.assertIn("Missing Permissions", i.followup.send.call_args.args[0])

    # ---- list

    async def test_list_shows_members_but_not_the_bot(self):
        self.known()
        self.thread.fetch_members.return_value = [MagicMock(id=BOT), MagicMock(id=GM), MagicMock(id=PLAYER)]
        i = self.interaction()
        await gmbot.thread_list.callback(i)
        text = self.told(i)
        self.assertIn(f"<#{THREAD}>** (open) · <@{GM}>, <@{PLAYER}>", text)
        self.assertNotIn(f"<@{BOT}>", text)
        self.assertNotIn("Server Members", text)

    async def test_list_explains_the_intent_when_it_sees_only_itself(self):
        self.known()
        self.thread.fetch_members.return_value = [MagicMock(id=BOT)]
        i = self.interaction()
        await gmbot.thread_list.callback(i)
        self.assertIn("Server Members Intent", self.told(i))

    async def test_list_forgets_deleted_threads(self):
        self.store.add(99, {"name": "Gone", "guild_id": GUILD, "parent_id": PARENT, "created_by": GM,
                            "created_at": "x"})
        i = self.interaction()
        await gmbot.thread_list.callback(i)
        self.assertIn("~~Gone~~", self.told(i))
        self.assertIsNone(self.store.get(99))

    async def test_list_when_empty(self):
        i = self.interaction()
        await gmbot.thread_list.callback(i)
        self.assertIn("No private threads yet", self.told(i))


class ScheduledIntoThreadTests(unittest.IsolatedAsyncioTestCase):
    async def test_archived_thread_is_reopened_before_posting(self):
        thread = MagicMock(spec=discord.Thread, archived=True)
        thread.edit, thread.send = AsyncMock(), AsyncMock()
        b = gmbot.bot
        with patch.object(b, "get_channel", return_value=thread), patch.object(b, "store") as store:
            await b.deliver({"id": 1, "channel_id": 5, "content": "Hello", "files": [],
                             "send_at": "2026-12-12T10:00:00+00:00"})
        thread.edit.assert_awaited_once_with(archived=False)
        thread.send.assert_awaited_once()
        store.remove.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
