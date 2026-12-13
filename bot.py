"""A Discord bot that posts the GM's messages, right away or at a scheduled time.

Slash commands (all but /roll and /check are hidden from everyone without Manage Server, unless you change
that in Server Settings > Integrations):
  /say [channel] [attachment]                post now
  /whisper <player> [attachment]             a secret note to one player, now or later
  /schedule new [channel] [attachment]       post later
  /schedule list                             what's waiting to go out
  /schedule edit <number> [channel] [attachment]
  /schedule cancel <number>
  /roll <dice> [label] [secret] [channel]   roll dice. For everyone. Public unless secret:True
  /thread new|add|remove|close|reopen|list  private side threads for some players and the GM
  /character link|list|show|set|refresh|unlink   each player's modifiers, from D&D Beyond or set by hand
  /check <skill> [player] [character] [roll] [secret] [everyone] [player2-4] [character2-4]
                                            roll a skill or save with a character's modifier. For everyone,
                                            public unless secret:True. The GM can roll by player or character,
                                            several at once, the whole party, or everyone here
"""
import io
import json
import logging
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

import character as chars
import checks
from dice import BadDice, roll as roll_dice, roll_line
from timeparse import parse_when

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GUILD_ID = int(os.getenv("GUILD_ID", "0").strip() or 0)
TZ = ZoneInfo(os.getenv("TIMEZONE", "America/Los_Angeles").strip())
ALLOWED_USERS = {int(x) for x in re.split(r"[,\s]+", os.getenv("ALLOWED_USER_IDS", "").strip()) if x}
# A message more than this late (e.g. the PC was off) is held back instead of posted. 0 = always post.
MAX_LATE = timedelta(minutes=int(os.getenv("MAX_LATE_MINUTES", "30").strip() or 0))
# The channel whose private threads hold each player's whispers. Unset: the channel /whisper is typed in.
NOTES_CHANNEL_ID = int(os.getenv("NOTES_CHANNEL_ID", "0").strip() or 0)
# Optional private channel where every whisper is copied, so the GM has a record.
GM_LOG_CHANNEL_ID = int(os.getenv("GM_LOG_CHANNEL_ID", "0").strip() or 0)
# Optional: the GM's D&D Beyond login cookie, to read their campaign's characters that aren't Public.
DDB_COBALT_SESSION = os.getenv("DDB_COBALT_SESSION", "").strip()

DATA = ROOT / "data"
FILES = DATA / "files"
MAX_LEN = 2000          # Discord's limit for a bot message
CHECK_SECONDS = 15

log = logging.getLogger("gmbot")

Channel = discord.TextChannel | discord.Thread | discord.VoiceChannel


# ---------------------------------------------------------------- storage

class Store:
    """Pending messages, kept in data/schedule.json so they survive restarts."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        FILES.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text("utf-8")) if path.exists() else {}
        self.next_id: int = data.get("next_id", 1)
        self.items: list[dict] = data.get("items", [])

    def save(self) -> None:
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
            delete_files(item.get("files", []))
        return item

    def pending(self) -> list[dict]:
        return sorted(self.items, key=lambda i: i["send_at"])


class NoteThreads:
    """Which private thread holds each player's notes, in data/note-threads.json.

    One thread per player per server, reused for every note."""

    def __init__(self, path: Path):
        self.path = path
        self.map: dict[str, int] = json.loads(path.read_text("utf-8")) if path.exists() else {}

    def get(self, guild_id: int, user_id: int) -> int | None:
        return self.map.get(f"{guild_id}:{user_id}")

    def set(self, guild_id: int, user_id: int, thread_id: int) -> None:
        self.map[f"{guild_id}:{user_id}"] = thread_id
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.map, indent=2), "utf-8")
        os.replace(tmp, self.path)


class PrivateThreads:
    """The private threads made with /thread new, in data/threads.json: thread id → name, server, parent
    channel, who made it and when. Who's in each thread isn't stored: Discord is asked, so it can't go stale."""

    def __init__(self, path: Path):
        self.path = path
        self.map: dict[str, dict] = json.loads(path.read_text("utf-8")) if path.exists() else {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.map, indent=2), "utf-8")
        os.replace(tmp, self.path)

    def add(self, thread_id: int, info: dict) -> None:
        self.map[str(thread_id)] = info
        self.save()

    def get(self, thread_id: int) -> dict | None:
        return self.map.get(str(thread_id))

    def remove(self, thread_id: int) -> None:
        if self.map.pop(str(thread_id), None) is not None:
            self.save()

    def in_guild(self, guild_id: int) -> list[tuple[int, dict]]:
        return sorted(((int(k), v) for k, v in self.map.items() if v["guild_id"] == guild_id),
                      key=lambda x: x[1]["name"].lower())


def delete_files(files: list[dict]) -> None:
    for f in files:
        (FILES / f["stored"]).unlink(missing_ok=True)


async def keep_attachment(att: discord.Attachment) -> dict:
    safe = re.sub(r"[^\w.-]", "_", att.filename)
    stored = f"{uuid.uuid4().hex[:10]}-{safe}"
    await att.save(FILES / stored)
    return {"stored": stored, "filename": att.filename}


# ---------------------------------------------------------------- helpers

def when_of(item: dict) -> datetime:
    return datetime.fromisoformat(item["send_at"])


def stamp(dt: datetime) -> str:
    """Discord timestamp: each viewer sees it in their own time zone."""
    ts = int(dt.timestamp())
    return f"<t:{ts}:F> (<t:{ts}:R>)"


def as_input(dt: datetime) -> str:
    return dt.astimezone(TZ).strftime("%Y-%m-%d %H:%M")


def preview(text: str, n: int = 60) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= n else one_line[: n - 1] + "…"


def cannot_post(channel, attachment: discord.Attachment | None) -> str | None:
    """Why the bot can't post there, or None if it can."""
    perms = channel.permissions_for(channel.guild.me)
    can_send = perms.send_messages_in_threads if isinstance(channel, discord.Thread) else perms.send_messages
    if not perms.view_channel or not can_send:
        return f"I don't have permission to post in {channel.mention}."
    if attachment and not perms.attach_files:
        return f"I don't have permission to attach files in {channel.mention}."
    return None


def message_box(default: str = "", required: bool = True, max_length: int = MAX_LEN) -> discord.ui.TextInput:
    return discord.ui.TextInput(
        label="Message", style=discord.TextStyle.paragraph, default=default or None,
        max_length=max_length, required=required,
        placeholder="Exactly what the players will see. Markdown, @mentions and emoji work.",
    )


def when_box(default: str = "", required: bool = True) -> discord.ui.TextInput:
    hint = "fri 7pm · tomorrow 18:30 · 12/14 7:30pm · in 2h"
    return discord.ui.TextInput(
        label=f"When ({TZ.key})" if required else f"When ({TZ.key}). Blank = now",
        default=default or None, max_length=60, required=required, placeholder=hint)


def future_time(text: str) -> datetime:
    """Parse a time the GM typed. ValueError (with a message for the GM) if it's bad or past."""
    send_at = parse_when(text, TZ)
    if send_at <= datetime.now(timezone.utc) + timedelta(seconds=5):
        raise ValueError(f"{stamp(send_at)} has already passed.")
    return send_at


def target_of(item: dict) -> str:
    """Where a scheduled item goes, for lists and reports."""
    if item.get("kind") == "whisper":
        return f"🤫 whisper to <@{item['target_id']}>"
    return f"<#{item['channel_id']}>"


def is_gm(interaction: discord.Interaction) -> bool:
    """Whether this person counts as the GM: on ALLOWED_USER_IDS if it's set, otherwise has Manage Server."""
    if ALLOWED_USERS:
        return interaction.user.id in ALLOWED_USERS
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and perms.manage_guild)


def note_parent(channel) -> discord.TextChannel | None:
    """The channel a private notes thread can be created in, if any."""
    if isinstance(channel, discord.Thread):
        channel = channel.parent
    return channel if isinstance(channel, discord.TextChannel) else None


# ---------------------------------------------------------------- modals

class SayModal(discord.ui.Modal):
    def __init__(self, channel, attachment: discord.Attachment | None):
        super().__init__(title=f"Post in #{channel.name}"[:45])
        self.channel, self.attachment = channel, attachment
        self.text = message_box(required=attachment is None)
        self.add_item(self.text)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()          # closes the form without posting anything
        files = [await self.attachment.to_file()] if self.attachment else []
        try:
            msg = await self.channel.send(self.text.value or None, files=files)
        except discord.HTTPException as e:
            await interaction.followup.send(
                f"Couldn't post in {self.channel.mention}: {e.text or e}\nYour text:\n```\n{self.text.value}\n```",
                ephemeral=True)
            return
        await report_privately(interaction, f"Posted: {msg.jump_url}")


class ScheduleModal(discord.ui.Modal):
    """Used both to create a scheduled message and to edit one."""

    def __init__(self, channel_id: int, attachment: discord.Attachment | None = None,
                 item_id: int | None = None, when_text: str = "", body: str = "",
                 body_required: bool = True):
        title = f"Edit scheduled message #{item_id}" if item_id else "Schedule a message"
        super().__init__(title=title)
        self.channel_id, self.attachment, self.item_id = channel_id, attachment, item_id
        self.body_required = body_required
        self.when = when_box(when_text)
        self.text = message_box(body, required=body_required)
        self.add_item(self.when)
        self.add_item(self.text)

    def again(self) -> "ScheduleModal":
        return ScheduleModal(self.channel_id, self.attachment, self.item_id,
                             self.when.value, self.text.value, self.body_required)

    async def on_submit(self, interaction: discord.Interaction):
        store: Store = interaction.client.store
        try:
            send_at = future_time(self.when.value)
        except ValueError as e:
            await interaction.response.send_message(str(e), view=RetryView(self.again), ephemeral=True)
            return

        item = None
        if self.item_id:
            item = store.get(self.item_id)
            if item is None or self.item_id in interaction.client.sending:
                await interaction.response.send_message(
                    f"#{self.item_id} has already been sent or cancelled. Your text:\n```\n{self.text.value}\n```",
                    ephemeral=True)
                return

        await interaction.response.defer()          # closes the form without posting anything
        new_files = [await keep_attachment(self.attachment)] if self.attachment else None

        if item is None:
            item = store.add({
                "channel_id": self.channel_id,
                "guild_id": interaction.guild_id,
                "send_at": send_at.isoformat(timespec="seconds"),
                "content": self.text.value,
                "files": new_files or [],
                "created_by": interaction.user.id,
            })
            verb = "Scheduled"
        else:
            if new_files is not None:
                delete_files(item.get("files", []))
                item["files"] = new_files
            item.update(channel_id=self.channel_id, send_at=send_at.isoformat(timespec="seconds"),
                        content=self.text.value)
            item.pop("error", None)
            store.save()
            verb = "Updated"

        extra = f" with {len(item['files'])} file(s)" if item["files"] else ""
        where = target_of(item) if item.get("kind") == "whisper" else f"in <#{self.channel_id}>"
        await report_privately(interaction, f"{verb} **#{item['id']}** for {stamp(send_at)}, {where}{extra}.")


class WhisperModal(discord.ui.Modal):
    """A secret note to one player. A blank When sends it now. A time schedules it."""

    def __init__(self, player: discord.Member, channel, attachment: discord.Attachment | None,
                 when_text: str = "", body: str = ""):
        super().__init__(title=f"Whisper to {player.display_name}"[:45])
        self.player, self.channel, self.attachment = player, channel, attachment
        self.text = message_box(body, required=attachment is None, max_length=MAX_LEN)
        self.when = when_box(when_text, required=False)
        self.add_item(self.text)
        self.add_item(self.when)

    def again(self) -> "WhisperModal":
        return WhisperModal(self.player, self.channel, self.attachment, self.when.value, self.text.value)

    async def on_submit(self, interaction: discord.Interaction):
        bot: GMBot = interaction.client
        item = {
            "kind": "whisper",
            "target_id": self.player.id,
            "channel_id": self.channel.id,       # where their notes thread is made, if NOTES_CHANNEL_ID isn't set
            "guild_id": interaction.guild_id,
            "content": self.text.value,
            "files": [],
            "created_by": interaction.user.id,
        }

        if self.when.value.strip():
            try:
                send_at = future_time(self.when.value)
            except ValueError as e:
                await interaction.response.send_message(str(e), view=RetryView(self.again), ephemeral=True)
                return
            await interaction.response.defer()      # closes the form without posting anything
            if self.attachment:
                item["files"] = [await keep_attachment(self.attachment)]
            item["send_at"] = send_at.isoformat(timespec="seconds")
            bot.store.add(item)
            await report_privately(interaction, f"Scheduled **#{item['id']}** for {stamp(send_at)}, "
                                                f"{target_of(item)}. I'll DM you how it was delivered.")
            return

        await interaction.response.defer()          # closes the form without posting anything
        blobs = [(self.attachment.filename, await self.attachment.read())] if self.attachment else []
        try:
            report = await bot.send_whisper(item, blobs)
        except (WhisperFailed, discord.HTTPException) as e:
            reason = e.text if isinstance(e, discord.HTTPException) else str(e)
            await interaction.followup.send(
                f"Couldn't whisper to {self.player.mention}: {reason}\nYour text:\n```\n{self.text.value}\n```",
                ephemeral=True)
            return
        await report_privately(interaction, report)


class CheckButton(discord.ui.DynamicItem[discord.ui.Button], template=r"check:(?P<id>\d+)"):
    """The roll button under a player-rolled check. Its custom_id holds the check number, so it keeps working
    after the bot restarts."""

    def __init__(self, check_id: int, label: str = "🎲 Roll", disabled: bool = False):
        super().__init__(discord.ui.Button(label=label, style=discord.ButtonStyle.primary,
                                           custom_id=f"check:{check_id}", disabled=disabled))
        self.check_id = check_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]), item.label or "🎲 Roll")

    async def callback(self, interaction: discord.Interaction):
        bot: GMBot = interaction.client
        item = bot.checks.get(self.check_id)
        if item is None or self.check_id in bot.rolling:
            await interaction.response.send_message("This check has already been rolled or was cancelled.",
                                                    ephemeral=True)
            return
        if interaction.user.id != item["player_id"] and not is_gm(interaction):
            await interaction.response.send_message(f"This roll is for <@{item['player_id']}>.", ephemeral=True,
                                                    allowed_mentions=discord.AllowedMentions.none())
            return
        bot.rolling.add(self.check_id)
        try:
            await interaction.response.edit_message(view=check_view(self.check_id, "🎲 Rolled", disabled=True))
            report = await bot.resolve_check(item, interaction.channel)
        except (CheckFailed, discord.HTTPException) as e:
            reason = e.text if isinstance(e, discord.HTTPException) else str(e)
            await bot.tell_gm(item, f"Check **#{self.check_id}** couldn't be rolled: {reason}\n"
                                    f"Fix it, then use `/check roll {self.check_id}`, or `/check cancel {self.check_id}`.")
            await interaction.followup.send("Something went wrong with this roll. The GM has been told.",
                                            ephemeral=True)
            await bot.set_check_button(item, button_label=checks.button_label(item))
            return
        finally:
            bot.rolling.discard(self.check_id)
        await bot.tell_gm(item, report)


def check_view(check_id: int, label: str, disabled: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(CheckButton(check_id, label, disabled))
    return view


async def report_privately(interaction: discord.Interaction, text: str):
    """Send a confirmation to the GM by DM, to keep the channel clear.

    If their DMs are closed, it falls back to an only-you-can-see reply. A form (modal) closes
    silently. A plain slash command has to answer something, so it shows "thinking…" for a
    moment, which is then deleted."""
    command = interaction.type is discord.InteractionType.application_command
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    try:
        await interaction.user.send(text)
    except discord.HTTPException:
        await interaction.followup.send(text, ephemeral=True)
        return
    if command:
        try:
            await interaction.delete_original_response()
        except discord.HTTPException:
            pass


class RetryView(discord.ui.View):
    def __init__(self, make_modal):
        super().__init__(timeout=900)
        self.make_modal = make_modal

    @discord.ui.button(label="Fix it", style=discord.ButtonStyle.primary)
    async def retry(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(self.make_modal())


# ---------------------------------------------------------------- the bot

PLAYER_COMMANDS = {"roll", "check"}     # commands everyone may use. The rest are the GM's.


class GMTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if (interaction.data or {}).get("name") in PLAYER_COMMANDS:
            return True
        if ALLOWED_USERS and interaction.user.id not in ALLOWED_USERS:
            if interaction.type == discord.InteractionType.application_command:
                await interaction.response.send_message(
                    "You don't have permission to use this command.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        log.exception("Command failed", exc_info=error)
        text = f"Something went wrong: {error}"
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)


class CheckFailed(Exception):
    """A check couldn't be rolled or posted. The message says why, for the GM."""


class WhisperFailed(Exception):
    """The note couldn't be delivered in any way. The message says why, for the GM."""


def as_files(blobs: list[tuple[str, bytes]]) -> list[discord.File]:
    """Fresh File objects. Each send needs its own, because sending consumes them."""
    return [discord.File(io.BytesIO(data), filename=name) for name, data in blobs]


async def send_note(dest, header: str, content: str, blobs: list[tuple[str, bytes]],
                    mentions: discord.AllowedMentions | None = None):
    """Send header + note as one message, or as two if together they're too long. (For the GM log.)"""
    kw = {"allowed_mentions": mentions} if mentions else {}
    if len(header) + 1 + len(content) <= MAX_LEN:
        await dest.send(f"{header}\n{content}", files=as_files(blobs), **kw)
    else:
        await dest.send(header, **kw)
        await dest.send(content or None, files=as_files(blobs), **kw)


class GMBot(discord.Client):
    def __init__(self):
        super().__init__(
            intents=discord.Intents.default(),
            allowed_mentions=discord.AllowedMentions(everyone=True, roles=True, users=True),
        )
        self.tree = GMTree(self)
        self.store = Store(DATA / "schedule.json")
        self.note_threads = NoteThreads(DATA / "note-threads.json")
        self.characters = chars.Characters(DATA / "characters.json")
        self.threads = PrivateThreads(DATA / "threads.json")
        self.checks = checks.CheckStore(DATA / "checks.json")
        self.sending: set[int] = set()
        self.rolling: set[int] = set()          # checks being rolled right now, so a double click rolls once

    async def setup_hook(self):
        self.add_dynamic_items(CheckButton)
        if GUILD_ID:
            guild = discord.Object(GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        log.info("Synced %d slash commands%s", len(synced), " to your server" if GUILD_ID else " globally")
        self.dispatch_loop.start()

    async def on_ready(self):
        log.info("Logged in as %s. Time zone %s. %d message(s) waiting.",
                 self.user, TZ.key, len(self.store.items))

    @tasks.loop(seconds=CHECK_SECONDS)
    async def dispatch_loop(self):
        now = datetime.now(timezone.utc)
        for item in self.store.pending():
            if when_of(item) > now:
                break
            if item.get("error") or item["id"] in self.sending:
                continue
            late = now - when_of(item)
            if MAX_LATE and late > MAX_LATE:
                minutes = int(late.total_seconds() // 60)
                await self.hold_back(item, f"missed, the bot was offline and came back {minutes} min late")
                continue
            await self.deliver(item)

    @dispatch_loop.before_loop
    async def _wait(self):
        await self.wait_until_ready()

    async def deliver(self, item: dict):
        number = item["id"]
        self.sending.add(number)
        try:
            if item.get("kind") == "whisper":
                blobs = [(f["filename"], (FILES / f["stored"]).read_bytes()) for f in item.get("files", [])]
                await self.tell_gm(item, f"Scheduled whisper **#{number}**: " + await self.send_whisper(item, blobs))
            else:
                channel = self.get_channel(item["channel_id"]) or await self.fetch_channel(item["channel_id"])
                if isinstance(channel, discord.Thread) and channel.archived:
                    await channel.edit(archived=False)      # a quiet thread archives itself after a week
                files = [discord.File(FILES / f["stored"], filename=f["filename"]) for f in item.get("files", [])]
                await channel.send(item["content"] or None, files=files)
        except WhisperFailed as e:
            await self.hold_back(item, str(e))
        except (discord.Forbidden, discord.NotFound, FileNotFoundError) as e:
            await self.hold_back(item, getattr(e, "text", None) or str(e))
        except (discord.HTTPException, OSError) as e:
            log.warning("#%d failed, will retry: %s", number, e)
        else:
            late = datetime.now(timezone.utc) - when_of(item)
            log.info("Sent #%d%s", number, f" ({late} late)" if late > timedelta(minutes=2) else "")
            self.store.remove(number)
        finally:
            self.sending.discard(number)

    async def hold_back(self, item: dict, reason: str):
        """Keep the message unsent and flagged in /schedule list until the GM edits or cancels it."""
        number = item["id"]
        log.warning("#%d not sent: %s", number, reason)
        item["error"] = reason
        self.store.save()
        await self.tell_gm(item, f"Scheduled message **#{number}** ({target_of(item)}) "
                                 f"was not sent ({reason}): {preview(item['content'], 80)}\n"
                                 f"Pick a new time with `/schedule edit {number}`, "
                                 f"or delete it with `/schedule cancel {number}`.")

    async def tell_gm(self, item: dict, text: str):
        try:
            user = self.get_user(item["created_by"]) or await self.fetch_user(item["created_by"])
            await user.send(text)
        except discord.HTTPException:
            pass

    # ------------------------------------------------------------ whispers

    async def send_whisper(self, item: dict, blobs: list[tuple[str, bytes]]) -> str:
        """Post the note in the player's private notes thread, where they can reply and the GM sees it all.

        Returns a one-line report for the GM. Raises WhisperFailed if it can't be delivered.
        Other discord.HTTPExceptions (Discord having trouble) pass through, so a scheduled
        whisper gets retried."""
        guild = self.get_guild(item["guild_id"])
        if guild is None:
            raise WhisperFailed("I'm no longer in that server")
        try:
            member = guild.get_member(item["target_id"]) or await guild.fetch_member(item["target_id"])
        except discord.NotFound:
            raise WhisperFailed(f"<@{item['target_id']}> isn't in the server any more") from None
        content = item["content"]

        thread = await self.notes_thread(guild, member, item)
        await thread.send(content or None, files=as_files(blobs))
        how = f"posted in {thread.mention}"

        log.info("Whispered to %s (%s)", member, how)
        problem = await self.log_whisper(member, how, content, blobs)
        return f"{member.mention}: {how}." + (f"\n⚠ {problem}" if problem else "")

    async def notes_thread(self, guild: discord.Guild, member: discord.Member, item: dict) -> discord.Thread:
        """The player's private notes thread, created on first use. Only they, the GM and the bot are in it.

        Creating a private thread leaves no trace in the parent channel, so other players can't
        tell a note exists. (Anyone with Manage Threads can still see private threads.)"""
        thread = None
        if thread_id := self.note_threads.get(guild.id, member.id):
            try:
                thread = guild.get_thread(thread_id) or await self.fetch_channel(thread_id)
            except discord.NotFound:
                thread = None
            except discord.Forbidden:
                raise WhisperFailed(f"I can't open their private notes thread <#{thread_id}> any more") from None

        if thread is None:
            try:
                channel_id = NOTES_CHANNEL_ID or item["channel_id"]
                channel = self.get_channel(channel_id) or await self.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden):
                channel = None
            parent = note_parent(channel)
            if parent is None:
                raise WhisperFailed("I can only make their private notes thread in a text channel. "
                                    "Set NOTES_CHANNEL_ID in .env, or use /whisper in a text channel")
            if not parent.permissions_for(member).view_channel:
                raise WhisperFailed(f"they can't see {parent.mention}, so I can't make their private notes "
                                    "thread there. Give them access, or use a channel they can see")
            try:
                thread = await parent.create_thread(
                    name=f"GM Notes - {member.display_name}"[:100], type=discord.ChannelType.private_thread,
                    invitable=False, auto_archive_duration=10080)
            except discord.Forbidden:
                raise WhisperFailed(f"I don't have permission to create private threads in {parent.mention} "
                                    "(I need Create Private Threads)") from None
            self.note_threads.set(guild.id, member.id, thread.id)
            await thread.send(f"{member.mention}, notes from the GM will appear here, and you can reply here too. "
                              f"Only you and the GM can see this thread.")

        try:
            if thread.archived:
                await thread.edit(archived=False)
            await thread.add_user(member)
        except discord.Forbidden:
            raise WhisperFailed(f"I couldn't reopen their private notes thread "
                                f"{thread.mention} (I need Manage Threads)") from None
        try:
            await thread.add_user(discord.Object(item["created_by"]))     # so the GM sees it in their list
        except discord.HTTPException:
            pass
        return thread

    async def log_whisper(self, member: discord.Member, how: str, content: str, blobs) -> str | None:
        """Copy the note to the GM log channel, if one is set. Returns a problem for the GM, or None."""
        if not GM_LOG_CHANNEL_ID:
            return None
        try:
            channel = self.get_channel(GM_LOG_CHANNEL_ID) or await self.fetch_channel(GM_LOG_CHANNEL_ID)
            await send_note(channel, f"🤫 **To {member.display_name}** ({how})", content, blobs,
                            mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("Couldn't copy a whisper to the GM log channel: %s", e)
            if isinstance(e, (discord.Forbidden, discord.NotFound)):
                return (f"It wasn't copied to the log channel <#{GM_LOG_CHANNEL_ID}>: I can't see or post "
                        f"there. In that channel's settings → Permissions, allow me View Channel, "
                        f"Send Messages and Attach Files.")
            return f"It wasn't copied to the log channel <#{GM_LOG_CHANNEL_ID}> ({e.text or e})."
        return None

    # ------------------------------------------------------------ checks

    async def post_check_prompt(self, player: discord.Member, item: dict, dest) -> str:
        """Post a player-rolled check: the prompt, @mentioning the player, with the roll button."""
        item = self.checks.add(item)
        prompt = item["prompt"] or f"Make a {chars.STATS[item['skill']]} check."
        try:
            msg = await dest.send(f"{player.mention} {prompt}", view=check_view(item["id"], checks.button_label(item)),
                                  allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[player]))
        except discord.HTTPException:
            self.checks.remove(item["id"])
            raise
        item.update(channel_id=dest.id, message_id=msg.id)
        self.checks.save()
        return (f"Check **#{item['id']}** for {player.mention}, {checks.describe(item)}: waiting for them to roll. "
                f"{msg.jump_url}\nI'll DM you the result. `/check roll {item['id']}` rolls it for them.")

    async def resolve_check(self, item: dict, dest) -> str:
        """Roll a check, post the result for players, log it, and return the GM's report.

        Raises CheckFailed if the player has no value for the skill or left the server."""
        guild = self.get_guild(item["guild_id"])
        try:
            member = guild and (guild.get_member(item["player_id"]) or await guild.fetch_member(item["player_id"]))
        except discord.NotFound:
            member = None
        if not member:
            raise CheckFailed(f"<@{item['player_id']}> isn't in the server any more")
        entry = self.characters.get(guild.id, member.id)
        modifier = chars.value_of(entry, item["skill"]) if entry else None
        if modifier is None:
            raise CheckFailed(f"{member.display_name} has no {chars.STATS[item['skill']]} value. "
                              f"Use `/character link` or `/character set`")
        result = checks.resolve(item, modifier, member.display_name)
        content = checks.player_message(item, result)
        msg = None
        if content:
            # A reply to the prompt, if the bot may (replying needs Read Message History). Else a plain message.
            can_reply = item.get("message_id") and getattr(dest, "guild", None) and \
                dest.permissions_for(dest.guild.me).read_message_history
            reply_to = (discord.MessageReference(message_id=item["message_id"], channel_id=item["channel_id"],
                                                 fail_if_not_exists=False) if can_reply else None)
            msg = await dest.send(content, reference=reply_to, allowed_mentions=discord.AllowedMentions.none())
        if item.get("id"):
            self.checks.remove(item["id"])
        log.info("Check for %s: %s rolled %d", member, item["skill"], result.roll.total)
        report = checks.gm_report(item, result, member.display_name, msg.jump_url if msg else None)
        if problem := await self.log_to_gm_channel(report):
            report += f"\n⚠ {problem}"
        return report

    async def set_check_button(self, item: dict, button_label: str | None = None, remove: bool = False):
        """Change or remove the roll button under a check's prompt. Problems are ignored: it's cosmetic."""
        try:
            channel = self.get_channel(item["channel_id"]) or await self.fetch_channel(item["channel_id"])
            view = None if remove else check_view(item["id"], button_label or "🎲 Rolled", disabled=button_label is None)
            await channel.get_partial_message(item["message_id"]).edit(view=view)
        except (discord.HTTPException, KeyError):
            pass

    async def log_to_gm_channel(self, text: str) -> str | None:
        """Copy a report to the GM log channel, if one is set. Returns a problem for the GM, or None."""
        if not GM_LOG_CHANNEL_ID:
            return None
        try:
            channel = self.get_channel(GM_LOG_CHANNEL_ID) or await self.fetch_channel(GM_LOG_CHANNEL_ID)
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("Couldn't copy to the GM log channel: %s", e)
            return f"It wasn't copied to the log channel <#{GM_LOG_CHANNEL_ID}> ({e.text or e})."
        return None


bot = GMBot()
gm_only = discord.Permissions(manage_guild=True)


@bot.tree.command(name="say", description="Post a message as the bot, right now")
@app_commands.describe(channel="Where to post (default: this channel)", attachment="A file or image to include")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def say(interaction: discord.Interaction, channel: Channel | None = None,
              attachment: discord.Attachment | None = None):
    target = channel or interaction.channel
    if problem := cannot_post(target, attachment):
        await interaction.response.send_message(problem, ephemeral=True)
        return
    await interaction.response.send_modal(SayModal(target, attachment))


@bot.tree.command(name="whisper", description="Send one player a secret note, now or later")
@app_commands.describe(player="Who gets the note", attachment="A file or image to include")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def whisper(interaction: discord.Interaction, player: discord.Member,
                  attachment: discord.Attachment | None = None):
    if player.bot:
        await interaction.response.send_message("Bots can't receive whispers.", ephemeral=True)
        return
    await interaction.response.send_modal(WhisperModal(player, interaction.channel, attachment))


async def post_roll(interaction: discord.Interaction, line: str, gm: bool, secret: bool | None,
                    channel=None):
    """Show a roll, for /roll and /check. Public unless secret is True, for the GM and players alike.
    A player's public roll is a reply to their own command, so Discord shows
    who rolled and a player can't post text that looks like the GM's. The GM's is posted as the bot."""
    secret = bool(secret)
    if not gm:
        await interaction.response.send_message(line, ephemeral=secret,
                                                allowed_mentions=discord.AllowedMentions.none())
        return
    if secret:
        if channel:
            line += f"\n-# Secret, so it wasn't posted in {channel.mention}. Leave out `secret` to post it."
        await interaction.response.send_message(line, ephemeral=True)
        return
    target = channel or interaction.channel
    if problem := cannot_post(target, None):
        await interaction.response.send_message(problem, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        msg = await target.send(line, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException as e:
        await interaction.followup.send(f"Couldn't post in {target.mention}: {e.text or e}\n{line}", ephemeral=True)
        return
    if target.id != interaction.channel_id:
        await report_privately(interaction, f"Rolled in {target.mention}: {line}\n{msg.jump_url}")
    else:
        try:
            await interaction.delete_original_response()      # the roll itself is the confirmation
        except discord.HTTPException:
            pass


@bot.tree.command(name="roll", description="Roll dice")
@app_commands.describe(dice="e.g. 1d20+5 · 2d20kh1+3 (advantage) · 2d20kl1 (disadvantage) · 8d6",
                       label="What it's for, shown with the roll, e.g. Stealth",
                       secret="True: only you see the roll. Default: public",
                       channel="GM only: where to post it (default: this channel)")
@app_commands.guild_only()
async def roll(interaction: discord.Interaction, dice: app_commands.Range[str, 1, 200],
               label: app_commands.Range[str, 1, 100] | None = None, secret: bool | None = None,
               channel: Channel | None = None):
    """Everyone can roll. Rolls are public unless secret:True. Players' rolls are posted as a reply to
    their own command, so Discord shows who rolled and a player can't post text that looks like the GM's."""
    gm = is_gm(interaction)
    if channel and not gm:
        await interaction.response.send_message(
            "Your rolls go in the channel you type `/roll` in. Leave out `channel`.", ephemeral=True)
        return
    try:
        line = roll_line(roll_dice(dice), label or "")
    except BadDice as e:
        await interaction.response.send_message(str(e), ephemeral=True)
        return
    await post_roll(interaction, line, gm, secret, channel)


schedule = app_commands.Group(name="schedule", description="Schedule messages, and see or change them",
                              default_permissions=gm_only, guild_only=True)
bot.tree.add_command(schedule)


@schedule.command(name="new", description="Schedule a message for the bot to post later")
@app_commands.describe(channel="Where to post (default: this channel)", attachment="A file or image to include")
async def schedule_new(interaction: discord.Interaction, channel: Channel | None = None,
                       attachment: discord.Attachment | None = None):
    target = channel or interaction.channel
    if problem := cannot_post(target, attachment):
        await interaction.response.send_message(problem, ephemeral=True)
        return
    await interaction.response.send_modal(ScheduleModal(target.id, attachment, body_required=attachment is None))


async def number_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower().lstrip("#")
    choices = []
    for item in bot.store.pending():
        if current and current not in str(item["id"]) and current not in item["content"].lower():
            continue
        hush = "🤫 " if item.get("kind") == "whisper" else ""
        label = f"#{item['id']} · {when_of(item).astimezone(TZ):%a %b %d %H:%M} · {hush}{preview(item['content'], 50)}"
        choices.append(app_commands.Choice(name=label[:100], value=item["id"]))
    return choices[:25]


@schedule.command(name="list", description="Show the messages waiting to be sent")
async def schedule_list(interaction: discord.Interaction):
    items = bot.store.pending()
    if not items:
        await interaction.response.send_message("Nothing scheduled.", ephemeral=True)
        return
    lines = []
    for n, item in enumerate(items):
        files = f" · {len(item['files'])} file(s)" if item.get("files") else ""
        error = f"\n  ⚠ Not sent: {item['error']}" if item.get("error") else ""
        line = (f"**#{item['id']}** · {stamp(when_of(item))} · {target_of(item)}{files}\n"
                f"  {preview(item['content'], 90) or '(no text)'}{error}")
        if sum(len(x) + 1 for x in lines) + len(line) > 1900:
            lines.append(f"…and {len(items) - n} more.")
            break
        lines.append(line)
    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@schedule.command(name="edit", description="Change the time, text, channel or file of a scheduled message")
@app_commands.describe(number="Which message",
                       channel="Move it to another channel",
                       attachment="Replace its file with this one")
@app_commands.autocomplete(number=number_autocomplete)
async def schedule_edit(interaction: discord.Interaction, number: int, channel: Channel | None = None,
                         attachment: discord.Attachment | None = None):
    item = bot.store.get(number)
    if item is None:
        await interaction.response.send_message(f"There's no scheduled message #{number}.", ephemeral=True)
        return
    if channel and (problem := cannot_post(channel, attachment)):
        await interaction.response.send_message(problem, ephemeral=True)
        return
    send_at = when_of(item)
    await interaction.response.send_modal(ScheduleModal(
        channel.id if channel else item["channel_id"], attachment, number,
        as_input(max(send_at, datetime.now(timezone.utc))), item["content"],
        body_required=not (attachment or item.get("files"))))


@schedule.command(name="cancel", description="Delete a scheduled message without sending it")
@app_commands.describe(number="Which message")
@app_commands.autocomplete(number=number_autocomplete)
async def schedule_cancel(interaction: discord.Interaction, number: int):
    if number in bot.sending:
        await interaction.response.send_message(f"#{number} is being sent right now.", ephemeral=True)
        return
    item = bot.store.remove(number)
    if item is None:
        await interaction.response.send_message(f"There's no scheduled message #{number}.", ephemeral=True)
        return
    await report_privately(interaction, f"Cancelled #{number}. Its text was:\n```\n{item['content'][:1800]}\n```")


# ---------------------------------------------------------------- /thread

thread_group = app_commands.Group(name="thread", description="Private side threads for some players and the GM",
                                  default_permissions=gm_only, guild_only=True)
bot.tree.add_command(thread_group)


async def thread_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower()
    return [app_commands.Choice(name=info["name"][:100], value=str(tid))
            for tid, info in bot.threads.in_guild(interaction.guild_id) if current in info["name"].lower()][:25]


class ThreadProblem(Exception):
    """Something the GM needs to fix before the /thread command can work. The message says what."""


async def pick_thread(interaction: discord.Interaction, choice: str | None) -> discord.Thread:
    """The thread a /thread command is about: the one picked, or the one the command was typed in."""
    if choice:
        if not choice.isdigit() or not bot.threads.get(int(choice)):
            raise ThreadProblem(f"I don't know a private thread called `{choice}`. Pick one from the list.")
        thread_id = int(choice)
    elif isinstance(interaction.channel, discord.Thread) and bot.threads.get(interaction.channel.id):
        thread_id = interaction.channel.id
    else:
        raise ThreadProblem("Type this in the private thread, or pick one with `thread`.")
    try:
        thread = interaction.guild.get_thread(thread_id) or await bot.fetch_channel(thread_id)
    except discord.NotFound:
        name = bot.threads.get(thread_id)["name"]
        bot.threads.remove(thread_id)
        raise ThreadProblem(f"**{name}** was deleted in Discord, so I've forgotten it.") from None
    except discord.Forbidden:
        raise ThreadProblem("I can't open that thread any more (I need View Channels and Manage Threads).") from None
    return thread


async def answer(interaction: discord.Interaction, text: str) -> None:
    """A reply only the GM sees, whether or not the command has answered already."""
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def unarchive(thread: discord.Thread) -> None:
    """Adding or removing people needs an open thread. A closed (locked) one stays locked."""
    if thread.archived:
        await thread.edit(archived=False)


def cannot_join(parent, member: discord.Member) -> str | None:
    if parent is not None and not parent.permissions_for(member).view_channel:
        return (f"{member.mention} can't see {parent.mention}, so they can't be in a thread under it. "
                f"Give them access to {parent.mention} first.")
    return None


@thread_group.command(name="new", description="Make a private thread for a player and you. Add more players later")
@app_commands.describe(name="What it's called, e.g. Thorin's dreams", player="The first player in it",
                       channel="The channel it goes under (default: this one). Players must be able to see it")
async def thread_new(interaction: discord.Interaction, name: app_commands.Range[str, 1, 100], player: discord.Member,
                     channel: discord.TextChannel | None = None):
    parent = channel or note_parent(interaction.channel)
    if parent is None:
        return await interaction.response.send_message(
            "Private threads go under a text channel. Use this in one, or pick a `channel`.", ephemeral=True)
    if player.bot:
        return await interaction.response.send_message("Bots can't be added to threads this way.", ephemeral=True)
    if problem := cannot_join(parent, player):
        return await interaction.response.send_message(problem, ephemeral=True)
    perms = parent.permissions_for(parent.guild.me)
    if not (perms.create_private_threads and perms.send_messages_in_threads and perms.manage_threads):
        return await interaction.response.send_message(
            f"I need Create Private Threads, Send Messages in Threads and Manage Threads in {parent.mention}. "
            f"Run `invite_link.py` to give me them (see the README).", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    try:
        thread = await parent.create_thread(name=name, type=discord.ChannelType.private_thread, invitable=False,
                                            auto_archive_duration=10080)
        bot.threads.add(thread.id, {"name": name, "guild_id": interaction.guild_id, "parent_id": parent.id,
                                    "created_by": interaction.user.id,
                                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        await thread.add_user(interaction.user)
        await thread.add_user(player)
        await thread.send(f"{player.mention}, this is a private thread with the GM. Only the people in it can see it.",
                          allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[player]))
    except discord.HTTPException as e:
        return await answer(interaction, f"Couldn't make the thread: {e.text or e}")
    await report_privately(interaction, f"Made the private thread {thread.mention} with {player.mention}. "
                                        f"Add more players with `/thread add`.")


@thread_group.command(name="add", description="Add a player to a private thread")
@app_commands.describe(player="Who to add", thread="Which thread (default: the one you're in)")
@app_commands.autocomplete(thread=thread_autocomplete)
async def thread_add(interaction: discord.Interaction, player: discord.Member, thread: str | None = None):
    try:
        t = await pick_thread(interaction, thread)
        if player.bot:
            raise ThreadProblem("Bots can't be added to threads this way.")
        if problem := cannot_join(t.parent, player):
            raise ThreadProblem(problem)
        await interaction.response.defer(ephemeral=True)
        await unarchive(t)
        await t.add_user(player)
        await t.send(f"{player.mention}, you've been added to this thread.",
                     allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[player]))
    except ThreadProblem as e:
        return await answer(interaction, str(e))
    except discord.HTTPException as e:
        return await answer(interaction, f"Couldn't add {player.mention}: {e.text or e}")
    await report_privately(interaction, f"Added {player.mention} to {t.mention}.")


@thread_group.command(name="remove", description="Take a player out of a private thread. They can't see it any more")
@app_commands.describe(player="Who to remove", thread="Which thread (default: the one you're in)")
@app_commands.autocomplete(thread=thread_autocomplete)
async def thread_remove(interaction: discord.Interaction, player: discord.Member, thread: str | None = None):
    try:
        t = await pick_thread(interaction, thread)
        await interaction.response.defer(ephemeral=True)
        await unarchive(t)
        await t.remove_user(player)
    except ThreadProblem as e:
        return await answer(interaction, str(e))
    except discord.HTTPException as e:
        return await answer(interaction, f"Couldn't remove {player.mention}: {e.text or e}")
    await report_privately(interaction, f"Removed {player.mention} from {t.mention}.")


@thread_group.command(name="close", description="Close a private thread: archived and locked, kept for the record")
@app_commands.describe(thread="Which thread (default: the one you're in)")
@app_commands.autocomplete(thread=thread_autocomplete)
async def thread_close(interaction: discord.Interaction, thread: str | None = None):
    try:
        t = await pick_thread(interaction, thread)
        await interaction.response.defer(ephemeral=True)
        await unarchive(t)
        await t.send("🔒 The GM closed this thread.")
        await t.edit(archived=True, locked=True)
    except ThreadProblem as e:
        return await answer(interaction, str(e))
    except discord.HTTPException as e:
        return await answer(interaction, f"Couldn't close it: {e.text or e}")
    await report_privately(interaction, f"Closed {t.mention}. `/thread reopen` opens it again.")


@thread_group.command(name="reopen", description="Open a closed private thread again")
@app_commands.describe(thread="Which thread")
@app_commands.autocomplete(thread=thread_autocomplete)
async def thread_reopen(interaction: discord.Interaction, thread: str):
    try:
        t = await pick_thread(interaction, thread)
        await interaction.response.defer(ephemeral=True)
        await t.edit(archived=False, locked=False)
        await t.send("🔓 The GM reopened this thread.")
    except ThreadProblem as e:
        return await answer(interaction, str(e))
    except discord.HTTPException as e:
        return await answer(interaction, f"Couldn't reopen it: {e.text or e}")
    await report_privately(interaction, f"Reopened {t.mention}.")


@thread_group.command(name="list", description="Your private threads, and who is in each")
async def thread_list(interaction: discord.Interaction):
    known = bot.threads.in_guild(interaction.guild_id)
    if not known:
        return await interaction.response.send_message("No private threads yet. Make one with `/thread new`.",
                                                       ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    lines, only_me = [], False
    for tid, info in known:
        try:
            t = interaction.guild.get_thread(tid) or await bot.fetch_channel(tid)
            members = [m.id for m in await t.fetch_members() if m.id != bot.user.id]
        except discord.NotFound:
            bot.threads.remove(tid)
            lines.append(f"~~{info['name']}~~: deleted in Discord, so I've forgotten it.")
            continue
        except discord.HTTPException as e:
            lines.append(f"**{info['name']}**: couldn't check it ({e.text or e}).")
            continue
        only_me = only_me or not members
        state = "closed" if t.locked else "open"
        who = ", ".join(f"<@{m}>" for m in members) or "nobody I can see"
        lines.append(f"**{t.mention}** ({state}) · {who}")
    text = "\n".join(lines)
    if only_me:
        text += ("\n\n⚠ If people are missing, turn on the **Server Members Intent**: Discord Developer Portal → "
                 "your application → Bot → Privileged Gateway Intents. Without it I can only see myself.")
    await interaction.followup.send(text[:MAX_LEN], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


# ---------------------------------------------------------------- /character

character = app_commands.Group(name="character", description="Each player's modifiers, from D&D Beyond or set by hand",
                               default_permissions=gm_only, guild_only=True)
bot.tree.add_command(character)


async def stat_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower()
    return [app_commands.Choice(name=name, value=key) for key, name in chars.STATS.items()
            if current in name.lower() or current in key][:25]


def stat_key(text: str) -> str | None:
    """A stat from autocomplete (its key) or typed by hand ("Sleight of Hand", "wis save")."""
    text = " ".join(text.lower().replace("-", " ").split())
    for key, name in chars.STATS.items():
        if text in (key.replace("-", " "), name.lower()):
            return key
    for a in chars.ABILITIES:
        if text in (chars.SHORT[a].lower(), f"{chars.SHORT[a].lower()} save"):
            return a if not text.endswith("save") else f"{a}-save"
    return None


async def fetch_and_store(guild_id: int, player: discord.Member, ddb_id: int) -> dict:
    data = await chars.fetch_ddb(ddb_id, DDB_COBALT_SESSION)
    return bot.characters.link(guild_id, player.id, ddb_id, chars.compute(data))


@character.command(name="link", description="Link a player to their D&D Beyond character and read its modifiers")
@app_commands.describe(player="Whose character it is",
                       url="The character's D&D Beyond link, e.g. https://www.dndbeyond.com/characters/12345678")
async def character_link(interaction: discord.Interaction, player: discord.Member, url: str):
    ddb_id = chars.parse_ddb_id(url)
    if ddb_id is None:
        await interaction.response.send_message(
            "That isn't a D&D Beyond character link. Open the character on D&D Beyond and copy the address: "
            "it looks like `https://www.dndbeyond.com/characters/12345678`.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        entry = await fetch_and_store(interaction.guild_id, player, ddb_id)
    except chars.FetchFailed as e:
        await interaction.followup.send(f"Couldn't read {player.mention}'s character: {e}.", ephemeral=True)
        return
    await interaction.followup.send(
        chars.sheet(entry, player.display_name) +
        "\nCheck these against the sheet. Fix any that are wrong with `/character set`.", ephemeral=True)


@character.command(name="list", description="Every character in this server, and which player it's linked to")
async def character_list(interaction: discord.Interaction):
    text = chars.roster(bot.characters.all_in(interaction.guild_id))
    await interaction.response.send_message(text[:MAX_LEN], ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())


@character.command(name="show", description="Show a player's modifiers")
@app_commands.describe(player="Whose character")
async def character_show(interaction: discord.Interaction, player: discord.Member):
    entry = bot.characters.get(interaction.guild_id, player.id)
    if entry is None:
        await interaction.response.send_message(
            f"{player.mention} has no character yet. Use `/character link`, or `/character set` to type values in.",
            ephemeral=True)
        return
    await interaction.response.send_message(chars.sheet(entry, player.display_name), ephemeral=True)


@character.command(name="set", description="Set one of a player's modifiers by hand. It wins over D&D Beyond")
@app_commands.describe(player="Whose character", stat="Which value, e.g. Perception or Wisdom save",
                       value="The modifier, e.g. +5 or -1. Or clear, to go back to D&D Beyond's number")
@app_commands.autocomplete(stat=stat_autocomplete)
async def character_set(interaction: discord.Interaction, player: discord.Member, stat: str,
                        value: app_commands.Range[str, 1, 10]):
    key = stat_key(stat)
    if key is None:
        await interaction.response.send_message(f"I don't know the stat `{stat}`. Pick one from the list.",
                                                ephemeral=True)
        return
    try:
        number = chars.parse_value(value)
    except ValueError as e:
        await interaction.response.send_message(str(e), ephemeral=True)
        return
    entry = bot.characters.set_override(interaction.guild_id, player.id, key, number, player.display_name)
    now = chars.value_of(entry, key)
    if number is None:
        what = (f"back to D&D Beyond's {now:+d}" if now is not None else "not set")
        text = f"{player.display_name}'s {chars.STATS[key]} is {what}."
    else:
        text = f"{player.display_name}'s {chars.STATS[key]} is now {number:+d}, set by hand."
    await interaction.response.send_message(text, ephemeral=True)


@character.command(name="refresh", description="Read characters from D&D Beyond again, e.g. after a level-up")
@app_commands.describe(player="Whose character (default: every linked character)")
async def character_refresh(interaction: discord.Interaction, player: discord.Member | None = None):
    if player:
        entry = bot.characters.get(interaction.guild_id, player.id)
        if not entry or not entry.get("ddb_id"):
            await interaction.response.send_message(
                f"{player.mention} isn't linked to D&D Beyond. Use `/character link`.", ephemeral=True)
            return
        targets = [(player.id, entry)]
    else:
        targets = [(uid, e) for uid, e in bot.characters.all_in(interaction.guild_id) if e.get("ddb_id")]
        if not targets:
            await interaction.response.send_message("Nobody is linked to D&D Beyond yet.", ephemeral=True)
            return
    await interaction.response.defer(ephemeral=True, thinking=True)
    lines = []
    for uid, entry in targets:
        member = interaction.guild.get_member(uid) or discord.Object(uid)
        name = getattr(member, "display_name", f"<@{uid}>")
        try:
            data = await chars.fetch_ddb(entry["ddb_id"], DDB_COBALT_SESSION)
        except chars.FetchFailed as e:
            lines.append(f"⚠ {name}: {e}.")
            continue
        new = bot.characters.link(interaction.guild_id, uid, entry["ddb_id"], chars.compute(data))
        changed = [chars.STATS[k] for k, v in new["values"].items() if entry.get("values", {}).get(k) != v]
        what = f"changed: {', '.join(changed)}" if changed else "no changes"
        lines.append(f"✓ {name} ({new['name']}, level {new['level']}): {what}.")
    await interaction.followup.send("\n".join(lines)[:MAX_LEN], ephemeral=True)


@character.command(name="unlink", description="Forget a player's character and any values set by hand")
@app_commands.describe(player="Whose character")
async def character_unlink(interaction: discord.Interaction, player: discord.Member):
    entry = bot.characters.unlink(interaction.guild_id, player.id)
    text = (f"Forgot {player.display_name}'s character ({entry['name']})." if entry
            else f"{player.mention} had no character.")
    await interaction.response.send_message(text, ephemeral=True)


# ---------------------------------------------------------------- /check

async def people_here(interaction: discord.Interaction, user_ids: list[int]) -> set[int]:
    """Which of these people are in the channel the command was typed in. In a thread: its members (what
    matters for private threads). In a channel: whoever can see it."""
    channel = interaction.channel
    if isinstance(channel, discord.Thread):
        return {m.id for m in await channel.fetch_members()}
    here = set()
    for uid in user_ids:
        member = interaction.guild.get_member(uid)
        if member is None:
            try:
                member = await interaction.guild.fetch_member(uid)
            except discord.NotFound:          # left the server
                continue
        if channel.permissions_for(member).view_channel:
            here.add(uid)
    return here


async def character_autocomplete(interaction: discord.Interaction, current: str):
    """Characters to pick: all of them for the GM, a player's own for a player."""
    current, gm = current.lower(), is_gm(interaction)
    names = sorted({e.get("name", "?") for uid, e in bot.characters.all_in(interaction.guild_id)
                    if gm or uid == interaction.user.id})
    return [app_commands.Choice(name=n[:100], value=n[:100]) for n in names if current in n.lower()][:25]


class CheckProblem(Exception):
    """Why /check can't roll. The message is shown only to whoever typed it."""


def find_character(guild_id: int, text: str) -> int:
    """The player whose character is called exactly this (any case, as autocomplete gives it)."""
    wanted = " ".join(text.lower().split())
    for uid, entry in bot.characters.all_in(guild_id):
        if entry.get("name", "").lower() == wanted:
            return uid
    raise CheckProblem(f"Nobody has a character called `{text}`. Pick one from the list.")


@bot.tree.command(name="check", description="Roll a skill, ability check or save with your character's modifier")
@app_commands.describe(skill="e.g. Perception, Wisdom save, Initiative",
                       player="GM only: whose character to roll for (default: yours)",
                       character="GM only: which character to roll for, by name (instead of `player`)",
                       roll="Advantage or disadvantage (default: normal)",
                       secret="True: only you see the roll. Default: public",
                       everyone="GM only: roll the whole party, or everyone in this thread or channel, highest first",
                       player2="GM only: another player to roll as well",
                       player3="GM only: another player to roll as well",
                       player4="GM only: another player to roll as well",
                       character2="GM only: another character to roll as well",
                       character3="GM only: another character to roll as well",
                       character4="GM only: another character to roll as well")
@app_commands.autocomplete(skill=stat_autocomplete, character=character_autocomplete,
                           character2=character_autocomplete, character3=character_autocomplete,
                           character4=character_autocomplete)
@app_commands.choices(roll=[app_commands.Choice(name="Normal", value="normal"),
                            app_commands.Choice(name="Advantage", value="advantage"),
                            app_commands.Choice(name="Disadvantage", value="disadvantage")],
                      everyone=[app_commands.Choice(name="Whole party", value="party"),
                                app_commands.Choice(name="Everyone here (this thread or channel)", value="here")])
@app_commands.guild_only()
async def quick_check(interaction: discord.Interaction, skill: str, player: discord.Member | None = None,
                      character: str | None = None, roll: str = "normal", secret: bool | None = None,
                      everyone: str | None = None,
                      player2: discord.Member | None = None, player3: discord.Member | None = None,
                      player4: discord.Member | None = None,
                      character2: str | None = None, character3: str | None = None, character4: str | None = None):
    """Everyone can check. Players roll their own linked character. The GM can roll for any players or
    characters, several at once, or for everyone in the party or in this thread ("does anyone notice?")."""
    def no(text: str):
        return interaction.response.send_message(text, ephemeral=True)

    gm = is_gm(interaction)
    players = [p for p in (player, player2, player3, player4) if p]
    names = [c for c in (character, character2, character3, character4) if c]
    targets = {p.id: p.mention for p in players}           # who to roll for → how to name them in a reply
    try:
        for name in names:
            targets.setdefault(find_character(interaction.guild_id, name), f"**{name}**")
    except CheckProblem as e:
        return await no(str(e))
    if not gm:
        if everyone or len(players) + len(names) > 1:
            return await no("Only the GM can roll for several characters at once.")
        if any(uid != interaction.user.id for uid in targets):
            return await no("You can only roll for your own character. Leave out `player` and `character`.")
    if everyone and targets:
        return await no("Pick players or characters, or `everyone`, not both.")
    key = stat_key(skill)
    if key is None:
        return await no(f"I don't know `{skill}`. Pick a skill, ability, save or Initiative from the list.")
    if everyone or len(targets) > 1:
        linked = sorted(bot.characters.all_in(interaction.guild_id), key=lambda x: x[1].get("name", ""))
        if everyone == "here":
            try:
                here = await people_here(interaction, [uid for uid, _ in linked])
            except discord.HTTPException as e:
                return await no(f"Couldn't tell who is in this channel: {e.text or e}")
            linked = [(uid, e) for uid, e in linked if uid in here]
        elif not everyone:
            linked = [(uid, e) for uid, e in linked if uid in targets]
        entries, seen = [], set()
        for _, entry in linked:
            same = entry.get("ddb_id") or id(entry)       # a character linked to two players is rolled once
            if same not in seen:
                seen.add(same)
                entries.append((entry.get("name", "?"), chars.value_of(entry, key)))
        text = checks.group_check(entries, key, roll)
        if not text:
            where = "in this channel " if everyone == "here" else ""
            return await no(f"Nobody {where}has a character with a {chars.STATS[key]} value. "
                            f"Use `/character link`, or `/character set` to type it in.")
        return await post_roll(interaction, text[:MAX_LEN], gm, secret)
    who, label = next(iter(targets.items()), (interaction.user.id, None))
    entry = bot.characters.get(interaction.guild_id, who)
    modifier = chars.value_of(entry, key) if entry else None
    if modifier is None:
        if who == interaction.user.id and gm:
            return await no("You don't have a character. Pick a `player` or `character` to roll for.")
        if who == interaction.user.id:
            return await no("You don't have a character yet. Ask the GM to link it with `/character link`.")
        return await no(f"{label} has no {chars.STATS[key]} value yet. "
                        f"Use `/character link`, or `/character set` to type it in.")
    line = checks.quick_line(entry["name"], key, modifier, roll)      # the character's name, e.g. Darret
    await post_roll(interaction, line, gm, secret)


if __name__ == "__main__":
    if not TOKEN:
        sys.exit("DISCORD_TOKEN is missing. Copy .env.example to .env and paste your bot token into it.")
    bot.run(TOKEN, root_logger=True)
