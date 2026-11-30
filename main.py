import logging
import os
import traceback

import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv

from channel_setup import setup_guild_channels, get_guild_channels
from leaderboard import build_leaderboard, get_leaderboard_message_id, set_leaderboard_message_id
from member_list import init_guild_members, count_tracked_users
from peak_rank import check_peaks, count_saved_peaks
from rank_pass import check_passes, count_saved_lrs

# Loading environment file
load_dotenv()
token = os.getenv('DISCORD_TOKEN')

# Intents
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

# Also write discord's logs to discord.log. Console logging stays on because we
# don't pass log_handler to bot.run(), so errors show up in the terminal.
file_handler = logging.FileHandler(filename='discord.log', encoding='utf-8', mode='w')
logging.getLogger('discord').addHandler(file_handler)


class MyBot(commands.Bot):
    async def setup_hook(self):
        print("setup_hook: loading extensions...")
        await self.load_extension("member_list")
        await self.load_extension("leaderboard")
        synced = await self.tree.sync()
        print(f"Synced {len(synced)} commands: {[c.name for c in synced]}")
        update_leaderboards.start()

    async def on_ready(self):
        print(f"Logged in as {self.user}")
        for guild in self.guilds:
            try:
                added = init_guild_members(guild)
                print(f"[{guild.name}] init members: {added}")
            except Exception:
                print(f"[{guild.name}] init_guild_members failed:")
                traceback.print_exc()
        print("Startup ID counts:\n")
        for guild in self.guilds:
            print(
                f"  [{guild.name}] tracked_users: {count_tracked_users(guild.id)}, "
                f"peak_ranks: {count_saved_peaks(guild.id)}, "
                f"rank_pass: {count_saved_lrs(guild.id)}"
            )
            print(
                f"  total: tracked_users {count_tracked_users()}, "
                f"peak_ranks {count_saved_peaks()}, rank_pass {count_saved_lrs()}"
            )

    async def on_guild_join(self, guild: discord.Guild):
        print(f"Joined {guild.name} ({guild.id})")
        init_guild_members(guild)

        if get_guild_channels(guild.id):
            return  # returning server, already configured

        channels = await setup_guild_channels(guild)
        if channels:
            print(f"[{guild.name}] saved channels: {channels}")
        else:
            print(f"[{guild.name}] setup did not complete")


bot = MyBot(command_prefix="!", intents=intents)


@tasks.loop(minutes=10)
async def update_leaderboards():
    for guild in bot.guilds:
        try:
            channels = get_guild_channels(guild.id)
            if not channels:
                continue
            channel = bot.get_channel(channels["leaderboard"])
            if channel is None:
                continue

            embed = await build_leaderboard(guild)
            if embed is None:
                continue

            msg_id = get_leaderboard_message_id(guild.id)
            if msg_id:
                try:
                    msg = await channel.fetch_message(msg_id)
                    await msg.edit(embed=embed)
                    continue
                except discord.NotFound:
                    pass  # message was deleted, post a fresh one
            msg = await channel.send(embed=embed)
            set_leaderboard_message_id(guild.id, msg.id)
        except discord.Forbidden:
            print(f"[{guild.name}] missing permission in leaderboard channel")
        except Exception:
            # one bad server must not stop the loop for everyone else
            print(f"[{guild.name}] leaderboard update failed:")
            traceback.print_exc()


@update_leaderboards.before_loop
async def before_update_leaderboards():
    await bot.wait_until_ready()

@tasks.loop(minutes=10)
async def update_peak_ranks():
    for guild in bot.guilds:
        try:
            channels = get_guild_channels(guild.id)
            if not channels or "peak_rank" not in channels:
                continue
            channel = bot.get_channel(channels["peak_rank"])
            if channel is None:
                continue

            role_id = channels.get("ping_role")

            
            for embed in await check_peaks(guild):
                await channel.send(
                    content=f"<@&{role_id}>" if role_id else None,
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions(roles=True),
                )
        except discord.Forbidden:
            print(f"[{guild.name}] missing permission in peak rank channel")
        except Exception:
            print(f"[{guild.name}] peak rank check failed:")
            traceback.print_exc()


@update_peak_ranks.before_loop
async def before_update_peak_ranks():
    await bot.wait_until_ready()

@tasks.loop(minutes=10)
async def update_rank_passes():
    for guild in bot.guilds:
        try:
            channels = get_guild_channels(guild.id)
            if not channels or "passing" not in channels:
                continue
            channel = bot.get_channel(channels["passing"])
            if channel is None:
                continue

            for text in await check_passes(guild):
                await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except discord.Forbidden:
            print(f"[{guild.name}] missing permission in passing channel")
        except Exception:
            print(f"[{guild.name}] rank pass check failed:")
            traceback.print_exc()


@update_rank_passes.before_loop
async def before_update_rank_passes():
    await bot.wait_until_ready()


# Extra command to rerun setup
@bot.tree.command(name="setup", description="Re-run channel setup")
@discord.app_commands.default_permissions(manage_guild=True)
@discord.app_commands.guild_only()
async def setup_cmd(interaction: discord.Interaction):
    await interaction.response.send_message("Setup card posted.", ephemeral=True)
    await setup_guild_channels(interaction.guild)


if __name__ == "__main__":
    bot.run(token)