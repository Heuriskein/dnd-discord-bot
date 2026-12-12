"""A Discord bot that posts the GM's messages, right away or at a scheduled time.

Slash commands (hidden from everyone without Manage Server, unless you change that in
Server Settings > Integrations):
  /say [channel] [attachment]                post now
  /schedule [channel] [attachment]           post later
  /scheduled list                            what's waiting to go out
  /scheduled edit <number> [channel] [attachment]
  /scheduled cancel <number>
"""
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

from timeparse import parse_when

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GUILD_ID = int(os.getenv("GUILD_ID", "0").strip() or 0)
TZ = ZoneInfo(os.getenv("TIMEZONE", "America/Los_Angeles").strip())
ALLOWED_USERS = {int(x) for x in re.split(r"[,\s]+", os.getenv("ALLOWED_USER_IDS", "").strip()) if x}
# A message more than this late (e.g. the PC was off) is held back instead of posted. 0 = always post.
MAX_LATE = timedelta(minutes=int(os.getenv("MAX_LATE_MINUTES", "30").strip() or 0))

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


def message_box(default: str = "", required: bool = True) -> discord.ui.TextInput:
    return discord.ui.TextInput(
        label="Message", style=discord.TextStyle.paragraph, default=default or None,
        max_length=MAX_LEN, required=required,
        placeholder="Exactly what the players will see. Markdown, @mentions and emoji work.",
    )


# ---------------------------------------------------------------- modals

class SayModal(discord.ui.Modal):
    def __init__(self, channel, attachment: discord.Attachment | None):
        super().__init__(title=f"Post in #{channel.name}"[:45])
        self.channel, self.attachment = channel, attachment
        self.text = message_box(required=attachment is None)
        self.add_item(self.text)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        files = [await self.attachment.to_file()] if self.attachment else []
        try:
            msg = await self.channel.send(self.text.value or None, files=files)
        except discord.HTTPException as e:
            await interaction.followup.send(
                f"Couldn't post in {self.channel.mention}: {e.text or e}\nYour text:\n```\n{self.text.value}\n```",
                ephemeral=True)
            return
        await interaction.followup.send(f"Posted: {msg.jump_url}", ephemeral=True)


class ScheduleModal(discord.ui.Modal):
    """Used both to create a scheduled message and to edit one."""

    def __init__(self, channel_id: int, attachment: discord.Attachment | None = None,
                 item_id: int | None = None, when_text: str = "", body: str = "",
                 body_required: bool = True):
        title = f"Edit scheduled message #{item_id}" if item_id else "Schedule a message"
        super().__init__(title=title)
        self.channel_id, self.attachment, self.item_id = channel_id, attachment, item_id
        self.body_required = body_required
        self.when = discord.ui.TextInput(
            label=f"When ({TZ.key})", default=when_text or None, max_length=60,
            placeholder="fri 7pm · tomorrow 18:30 · 12/14 7:30pm · in 2h")
        self.text = message_box(body, required=body_required)
        self.add_item(self.when)
        self.add_item(self.text)

    def again(self) -> "ScheduleModal":
        return ScheduleModal(self.channel_id, self.attachment, self.item_id,
                             self.when.value, self.text.value, self.body_required)

    async def on_submit(self, interaction: discord.Interaction):
        store: Store = interaction.client.store
        try:
            send_at = parse_when(self.when.value, TZ)
            if send_at <= datetime.now(timezone.utc) + timedelta(seconds=5):
                raise ValueError(f"{stamp(send_at)} has already passed.")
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

        await interaction.response.defer(ephemeral=True, thinking=True)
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
        await interaction.followup.send(
            f"{verb} **#{item['id']}** for {stamp(send_at)} in <#{self.channel_id}>{extra}.", ephemeral=True)


class RetryView(discord.ui.View):
    def __init__(self, make_modal):
        super().__init__(timeout=900)
        self.make_modal = make_modal

    @discord.ui.button(label="Fix it", style=discord.ButtonStyle.primary)
    async def retry(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(self.make_modal())


# ---------------------------------------------------------------- the bot

class GMTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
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


class GMBot(discord.Client):
    def __init__(self):
        super().__init__(
            intents=discord.Intents.default(),
            allowed_mentions=discord.AllowedMentions(everyone=True, roles=True, users=True),
        )
        self.tree = GMTree(self)
        self.store = Store(DATA / "schedule.json")
        self.sending: set[int] = set()

    async def setup_hook(self):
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
            channel = self.get_channel(item["channel_id"]) or await self.fetch_channel(item["channel_id"])
            files = [discord.File(FILES / f["stored"], filename=f["filename"]) for f in item.get("files", [])]
            await channel.send(item["content"] or None, files=files)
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
        """Keep the message unsent and flagged in /scheduled list until the GM edits or cancels it."""
        number = item["id"]
        log.warning("#%d not sent: %s", number, reason)
        item["error"] = reason
        self.store.save()
        await self.tell_gm(item, f"Scheduled message **#{number}** for <#{item['channel_id']}> "
                                 f"was not sent ({reason}): {preview(item['content'], 80)}\n"
                                 f"Pick a new time with `/scheduled edit {number}`, "
                                 f"or delete it with `/scheduled cancel {number}`.")

    async def tell_gm(self, item: dict, text: str):
        try:
            user = self.get_user(item["created_by"]) or await self.fetch_user(item["created_by"])
            await user.send(text)
        except discord.HTTPException:
            pass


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


@bot.tree.command(name="schedule", description="Schedule a message for the bot to post later")
@app_commands.describe(channel="Where to post (default: this channel)", attachment="A file or image to include")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def schedule(interaction: discord.Interaction, channel: Channel | None = None,
                   attachment: discord.Attachment | None = None):
    target = channel or interaction.channel
    if problem := cannot_post(target, attachment):
        await interaction.response.send_message(problem, ephemeral=True)
        return
    await interaction.response.send_modal(ScheduleModal(target.id, attachment, body_required=attachment is None))


scheduled = app_commands.Group(name="scheduled", description="See and change scheduled messages",
                               default_permissions=gm_only, guild_only=True)
bot.tree.add_command(scheduled)


async def number_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower().lstrip("#")
    choices = []
    for item in bot.store.pending():
        if current and current not in str(item["id"]) and current not in item["content"].lower():
            continue
        label = f"#{item['id']} · {when_of(item).astimezone(TZ):%a %b %d %H:%M} · {preview(item['content'], 50)}"
        choices.append(app_commands.Choice(name=label[:100], value=item["id"]))
    return choices[:25]


@scheduled.command(name="list", description="Show the messages waiting to be sent")
async def scheduled_list(interaction: discord.Interaction):
    items = bot.store.pending()
    if not items:
        await interaction.response.send_message("Nothing scheduled.", ephemeral=True)
        return
    lines = []
    for n, item in enumerate(items):
        files = f" · {len(item['files'])} file(s)" if item.get("files") else ""
        error = f"\n  ⚠ Not sent: {item['error']}" if item.get("error") else ""
        line = (f"**#{item['id']}** · {stamp(when_of(item))} · <#{item['channel_id']}>{files}\n"
                f"  {preview(item['content'], 90) or '(no text)'}{error}")
        if sum(len(x) + 1 for x in lines) + len(line) > 1900:
            lines.append(f"…and {len(items) - n} more.")
            break
        lines.append(line)
    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@scheduled.command(name="edit", description="Change the time, text, channel or file of a scheduled message")
@app_commands.describe(number="Which message", channel="Move it to another channel",
                       attachment="Replace its file with this one")
@app_commands.autocomplete(number=number_autocomplete)
async def scheduled_edit(interaction: discord.Interaction, number: int, channel: Channel | None = None,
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


@scheduled.command(name="cancel", description="Delete a scheduled message without sending it")
@app_commands.describe(number="Which message")
@app_commands.autocomplete(number=number_autocomplete)
async def scheduled_cancel(interaction: discord.Interaction, number: int):
    if number in bot.sending:
        await interaction.response.send_message(f"#{number} is being sent right now.", ephemeral=True)
        return
    item = bot.store.remove(number)
    if item is None:
        await interaction.response.send_message(f"There's no scheduled message #{number}.", ephemeral=True)
        return
    await interaction.response.send_message(
        f"Cancelled #{number}. Its text was:\n```\n{item['content'][:1800]}\n```", ephemeral=True)


if __name__ == "__main__":
    if not TOKEN:
        sys.exit("DISCORD_TOKEN is missing. Copy .env.example to .env and paste your bot token into it.")
    bot.run(TOKEN, root_logger=True)
