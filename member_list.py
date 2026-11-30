import asyncio
import json
import traceback
from pathlib import Path
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

MEMBERS_FILE = Path(__file__).parent / "tracked_users.json"

# File format (one entry per server, one per member):
# {
#   "<guild_id>": {
#     "<discord_user_id>": "<ladder player_id>" or null
#   }
# }
# The old format (a plain list of user IDs per server) is converted automatically.


# ---------- persistence ----------
def _load() -> dict:
    if not MEMBERS_FILE.exists():
        return {}
    try:
        text = MEMBERS_FILE.read_text().strip()
        return json.loads(text) if text else {}  # an empty file counts as "no data yet"
    except json.JSONDecodeError:
        # Corrupt file: keep a copy for inspection and start fresh instead of crashing
        MEMBERS_FILE.replace(MEMBERS_FILE.with_suffix(".json.bak"))
        print("tracked_users.json was unreadable; moved it to tracked_users.json.bak")
        return {}


def _save(data: dict) -> None:
    # Write to a temp file, then swap it in, so a crash mid-write can't leave an empty file
    tmp = MEMBERS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(MEMBERS_FILE)


def _guild_users(data: dict, guild_id: int) -> dict:
    """Return {user_id_str: lounge_or_None} for a server, converting the old list format."""
    raw = data.get(str(guild_id), {})
    if isinstance(raw, list):
        raw = {str(uid): None for uid in raw}
    data[str(guild_id)] = raw
    return raw


def get_tracked_users(guild_id: int) -> list[int]:
    """List of Discord IDs on a server's list."""
    return [int(uid) for uid in _guild_users(_load(), guild_id)]


def get_tracked_profiles(guild_id: int) -> dict[int, Optional[str]]:
    """{discord_id: ladder player_id or None} for a server. Used by the leaderboard."""
    return {int(uid): lounge for uid, lounge in _guild_users(_load(), guild_id).items()}


def count_tracked_users(guild_id: Optional[int] = None) -> int:
    """Number of Discord IDs in tracked_users.json (one server, or all servers if no ID given)."""
    data = _load()
    if guild_id is not None:
        return len(data.get(str(guild_id), {}))
    return sum(len(users) for users in data.values())


def add_tracked_user(guild_id: int, user_id: int, lounge: Optional[str] = None) -> bool:
    """Add a user (and optionally their ladder profile). Returns True if newly added."""
    data = _load()
    users = _guild_users(data, guild_id)
    key = str(user_id)
    added = key not in users
    if added or lounge is not None:
        users[key] = lounge if lounge is not None else users.get(key)
        _save(data)
    return added


def remove_tracked_user(guild_id: int, user_id: int) -> bool:
    data = _load()
    users = _guild_users(data, guild_id)
    if str(user_id) not in users:
        return False
    del users[str(user_id)]
    _save(data)
    return True


def init_guild_members(guild: discord.Guild) -> int:
    """Fill a server's list with all non-bot members, but only if it has no list yet."""
    data = _load()
    if str(guild.id) in data:
        return 0
    data[str(guild.id)] = {str(m.id): None for m in guild.members if not m.bot}
    _save(data)
    return len(data[str(guild.id)])


# ---------- commands ----------
class MemberList(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        # Without this, an error after defer() leaves Discord stuck on "thinking..."
        traceback.print_exception(type(error), error, error.__traceback__)
        msg = "Something went wrong. Check the bot's console for the error."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="addme", description="Add yourself to the leaderboard list")
    @app_commands.describe(lounge="Your ladder player ID or exact player name (optional)")
    @app_commands.guild_only()
    async def addme(self, interaction: discord.Interaction, lounge: Optional[str] = None):
        await interaction.response.defer(ephemeral=True)

        player_id = None
        player_name = None
        if lounge:
            from leaderboard import fetch_player  # imported here to avoid a circular import
            async with aiohttp.ClientSession() as session:
                player = await fetch_player(session, asyncio.Semaphore(1), lounge.strip())
            if player is None:
                return await interaction.followup.send(
                    "I couldn't find that player on the ladder. Check the ID or exact name.",
                    ephemeral=True,
                )
            player_id = str(player["player_id"])
            player_name = player["player_name"]

        added = add_tracked_user(interaction.guild_id, interaction.user.id, player_id)
        if added:
            msg = "You've been added to the list."
            if player_name:
                msg += f" Linked to **{player_name}**."
        elif player_name:
            msg = f"You're already on the list. Your ladder profile is now **{player_name}**."
        else:
            msg = "You're already on the list."
        await interaction.followup.send(msg, ephemeral=True)

    @app_commands.command(name="removeme", description="Remove yourself from the leaderboard list")
    @app_commands.guild_only()
    async def removeme(self, interaction: discord.Interaction):
        if remove_tracked_user(interaction.guild_id, interaction.user.id):
            msg = "You've been removed from the list."
        else:
            msg = "You weren't on the list."
        await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="listmembers", description="Show who is on the list")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def listmembers(self, interaction: discord.Interaction):
        users = get_tracked_users(interaction.guild_id)
        if not users:
            return await interaction.response.send_message("The list is empty.", ephemeral=True)
        mentions = ", ".join(f"<@{uid}>" for uid in users)
        if len(mentions) > 1900:
            mentions = mentions[:1900] + "..."
        await interaction.response.send_message(
            f"**{len(users)} on the list:** {mentions}", ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        data = _load()
        if data.pop(str(guild.id), None) is not None:
            _save(data)


async def setup(bot: commands.Bot):
    await bot.add_cog(MemberList(bot))