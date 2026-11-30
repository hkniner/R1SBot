import asyncio
import json
from pathlib import Path
from typing import Optional

import discord
from discord.ext import commands

CONFIG_FILE = Path("channel_config.json")

# key -> (label, description shown on the card)
CHANNEL_KEYS = {
    "leaderboard": ("Leaderboard", "Where the leaderboard is posted"),
    "passing": ("Passing Messages", "Where passing messages are sent"),
    "peak_rank": ("Peak Rank Messages", "Where peak rank announcements go"),
}

# key -> (label, description shown on the card)
ROLE_KEYS = {
    "ping_role": ("Ping Role", "Role pinged when messages are posted"),
}


# ---------- persistence ----------
def load_config() -> dict:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {}


def save_guild_channels(guild_id: int, channels: dict) -> None:
    data = load_config()
    data[str(guild_id)] = channels
    CONFIG_FILE.write_text(json.dumps(data, indent=2))


def get_guild_channels(guild_id: int) -> Optional[dict]:
    """Use this anywhere else in your bot to look up saved channel IDs."""
    return load_config().get(str(guild_id))


# ---------- the card ----------
class ChannelSetupView(discord.ui.View):
    def __init__(self, guild: discord.Guild, timeout: float = 600):
        super().__init__(timeout=timeout)
        self.guild = guild
        self.selected: dict[str, int] = {}
        self.result: asyncio.Future = asyncio.get_running_loop().create_future()

        for key, (label, _) in CHANNEL_KEYS.items():
            select = discord.ui.ChannelSelect(
                placeholder=f"Select the {label} channel",
                channel_types=[discord.ChannelType.text],
                min_values=1,
                max_values=1,
                custom_id=f"setup_{key}",
            )
            select.callback = self._make_callback(key, select)
            self.add_item(select)

        for key, (label, _) in ROLE_KEYS.items():
            role_select = discord.ui.RoleSelect(
                placeholder=f"Select the {label}",
                min_values=1,
                max_values=1,
                custom_id=f"setup_{key}",
            )
            role_select.callback = self._make_callback(key, role_select)
            self.add_item(role_select)

    def _make_callback(self, key: str, select: discord.ui.ChannelSelect):
        async def callback(interaction: discord.Interaction):
            self.selected[key] = select.values[0].id
            await interaction.response.edit_message(embed=self.build_embed(), view=self)
        return callback

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="Channel Setup",
            description="Pick a channel for each feature below, then press **Confirm**.",
            color=discord.Color.blurple(),
        )
        for key, (label, desc) in CHANNEL_KEYS.items():
            chan_id = self.selected.get(key)
            value = f"<#{chan_id}>" if chan_id else "*Not selected*"
            embed.add_field(name=label, value=f"{desc}\n{value}", inline=False)
        for key, (label, desc) in ROLE_KEYS.items():
            role_id = self.selected.get(key)
            value = f"<@&{role_id}>" if role_id else "*Not selected*"
            embed.add_field(name=label, value=f"{desc}\n{value}", inline=False)
        embed.set_footer(text="Only members with Manage Server can complete setup.")
        return embed

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success, row=4)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message(
                "You need the Manage Server permission to do this.", ephemeral=True
            )
        all_keys = {**CHANNEL_KEYS, **ROLE_KEYS}
        missing = [all_keys[k][0] for k in all_keys if k not in self.selected]
        if missing:
            return await interaction.response.send_message(
                f"Still missing: {', '.join(missing)}", ephemeral=True
            )

        for item in self.children:
            item.disabled = True
        embed = self.build_embed()
        embed.title = "Setup complete"
        embed.color = discord.Color.green()
        await interaction.response.edit_message(embed=embed, view=self)

        if not self.result.done():
            self.result.set_result(dict(self.selected))
        self.stop()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                "You need the Manage Server permission to do this.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self):
        if not self.result.done():
            self.result.set_result(None)


def _find_setup_channel(guild: discord.Guild) -> Optional[discord.TextChannel]:
    me = guild.me
    if guild.system_channel and guild.system_channel.permissions_for(me).send_messages:
        return guild.system_channel
    for ch in guild.text_channels:
        if ch.permissions_for(me).send_messages:
            return ch
    return None


# ---------- the function you asked for ----------
async def setup_guild_channels(guild: discord.Guild) -> Optional[dict]:
    """
    Posts the setup card in the guild, waits for an admin to choose the
    leaderboard, passing, and peak rank channels, saves them, and returns:
        {"leaderboard": <id>, "passing": <id>, "peak_rank": <id>, "ping_role": <id>}
    Returns None if setup timed out or no channel could be posted in.
    """
    channel = _find_setup_channel(guild)
    if channel is None:
        return None

    view = ChannelSetupView(guild)
    await channel.send(
        content=(guild.owner.mention if guild.owner else None),
        embed=view.build_embed(),
        view=view,
    )

    channels = await view.result
    if channels is None:
        return None

    save_guild_channels(guild.id, channels)
    return channels


# ---------- wiring it up ----------
intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_guild_join(guild: discord.Guild):
    channels = await setup_guild_channels(guild)
    if channels:
        print(f"[{guild.name}] saved channels: {channels}")
    else:
        print(f"[{guild.name}] setup did not complete")


# Optional: let admins re-run setup later
@bot.tree.command(name="setup", description="Re-run channel setup")
@discord.app_commands.default_permissions(manage_guild=True)
async def setup_cmd(interaction: discord.Interaction):
    await interaction.response.send_message("Setup card posted.", ephemeral=True)
    await setup_guild_channels(interaction.guild)


@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"Logged in as {bot.user}")


if __name__ == "__main__":
    bot.run("YOUR_BOT_TOKEN")