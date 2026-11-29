import discord
from discord.ext import commands
import logging
from dotenv import load_dotenv
import os

#Loading environment file
load_dotenv()
token = os.getenv('DISCORD_TOKEN')

#Setting up discord intents
handler = logging.FileHandler(filename='discord.log',encoding='utf-8',mode='w')
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

