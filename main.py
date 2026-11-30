import discord
from discord.ext import commands
import logging
from dotenv import load_dotenv
import os
from channel_setup import *
from member_list import *

#Loading environment file
load_dotenv()
token = os.getenv('DISCORD_TOKEN')

#Setting up discord intents
handler = logging.FileHandler(filename='discord.log',encoding='utf-8',mode='w')
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

#Initalizing the bot
class MyBot(commands.Bot):
    async def setup_hook(self):
        await self.load_extension("member_list")
        synced = await self.tree.sync()
        print(f"Synced {len(synced)} commands: {[c.name for c in synced]}")

bot = MyBot(command_prefix="!", intents=intents)

#Setting up the guild id on join
@bot.event
async def on_guild_join(guild: discord.Guild):
    guild_id = guild.id
    print(f"Joined {guild.name} ({guild_id})")

    channels = await setup_guild_channels(guild)

#Getting the guild channels
@bot.event
async def on_guild_join(guild: discord.Guild):
    channels = await setup_guild_channels(guild)
    if channels:
        print(f"[{guild.name}] saved channels: {channels}")
    else:
        print(f"[{guild.name}] setup did not complete")

#Extra command to rerun setup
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
    bot.run(token)


