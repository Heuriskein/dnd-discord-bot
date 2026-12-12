"""Open the bot's invite link in your browser, with every permission it needs already set.

    .venv\\Scripts\\python invite_link.py           opens it, and copies it to the clipboard
    .venv\\Scripts\\python invite_link.py --print   only prints it

Opening the link for a bot that's already in your server updates its role to exactly these
permissions, so this list is the single source of truth: add to it when a feature needs more.
The application ID is read from the token in .env (its first part is the bot's ID), and the
token itself is never printed.
"""
import base64
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

import discord
from dotenv import load_dotenv

PERMISSIONS = discord.Permissions(
    view_channel=True,
    send_messages=True,
    send_messages_in_threads=True,
    embed_links=True,
    attach_files=True,
    read_message_history=True,   # so a check's result can reply to its prompt
    mention_everyone=True,
    # /whisper: each player's private notes thread
    create_private_threads=True,
    manage_threads=True,
)
SCOPES = "bot+applications.commands"


def app_id_from_token(token: str) -> int:
    first = token.split(".")[0]
    return int(base64.b64decode(first + "=" * (-len(first) % 4)))


def main():
    load_dotenv(Path(__file__).parent / ".env")
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        sys.exit("DISCORD_TOKEN is missing from .env.")
    try:
        app_id = app_id_from_token(token)
    except ValueError:
        sys.exit("Couldn't read the application ID from the token. Copy the Application ID from "
                 "Developer Portal > General Information and use it as client_id in the link below.")
    guild = os.getenv("GUILD_ID", "").strip()
    url = (f"https://discord.com/oauth2/authorize?client_id={app_id}"
           f"&permissions={PERMISSIONS.value}&scope={SCOPES}")
    if guild:
        url += f"&guild_id={guild}&disable_guild_select=true"
    print("Permissions:", ", ".join(name for name, on in PERMISSIONS if on))
    print()
    print(url)
    if "--print" in sys.argv:
        return
    if sys.platform == "win32":
        subprocess.run("clip", input=url, text=True, check=False)
        print("\nCopied to the clipboard.")
    if webbrowser.open(url):
        print("Opened in your browser. Click Authorize there.")


if __name__ == "__main__":
    main()
