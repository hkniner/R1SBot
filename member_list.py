import json
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

MEMBERS_FILE = Path(__file__).parent / "tracked_users.json"


# ---------- persistence (same pattern as channel_setup.py) ----------
def _load() -> dict:
    if MEMBERS_FILE.exists():
        return json.loads(MEMBERS_FILE.read_text())
    return {}


def _save(data: dict) -> None:
    MEMBERS_FILE.write_text(json.dumps(data, indent=2))


def get_tracked_users(guild_id: int) -> list[int]:
    """Use this anywhere in your bot to pull the list of Discord IDs for a server."""
    return [int(uid) for uid in _load().get(str(guild_id), [])]


def add_tracked_user(guild_id: int, user_id: int) -> bool:
    """Returns True if added, False if they were already on the list."""
    data = _load()
    users = data.setdefault(str(guild_id), [])
    if user_id in users:
        return False
    users.append(user_id)
    _save(data)
    return True


def remove_tracked_user(guild_id: int, user_id: int) -> bool:
    """Returns True if removed, False if they weren't on the list."""
    data = _load()
    users = data.get(str(guild_id), [])
    if user_id not in users:
        return False
    users.remove(user_id)
    data[str(guild_id)] = users
    _save(data)
    return True

def init_guild_members(guild: discord.Guild) -> int:
    """Fill a server's list with all non-bot members, but only if it has no list yet."""
    data = _load()
    if str(guild.id) in data:
        return 0  # already initialized, don't undo anyone's /removeme
    users = [m.id for m in guild.members if not m.bot]
    data[str(guild.id)] = users
    _save(data)
    return len(users)


# ---------- commands ----------
class MemberList(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="addme", description="Add yourself to this server's list")
    @app_commands.guild_only()
    async def addme(self, interaction: discord.Interaction):
        if add_tracked_user(interaction.guild_id, interaction.user.id):
            msg = "You've been added to the list."
        else:
            msg = "You're already on the list."
        await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="removeme", description="Remove yourself from this server's list")
    @app_commands.guild_only()
    async def removeme(self, interaction: discord.Interaction):
        if remove_tracked_user(interaction.guild_id, interaction.user.id):
            msg = "You've been removed from the list."
        else:
            msg = "You weren't on the list."
        await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="listmembers", description="Show how many people are on the list")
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

    # Optional: drop a server's list when the bot is removed
    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        data = _load()
        if data.pop(str(guild.id), None) is not None:
            _save(data)


async def setup(bot: commands.Bot):
    await bot.add_cog(MemberList(bot))
