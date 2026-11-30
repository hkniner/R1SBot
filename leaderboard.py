import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiohttp
import discord
from discord.ext import commands

from member_list import get_tracked_profiles

# ---------- settings ----------
API_BASE = os.getenv("LADDER_API_BASE", "https://www.mkwlounge.gg/api")  # confirm this
LADDER_TYPE = "rt"          # "rt" or "ct"
MAX_ROWS = 40               # keeps the embed under Discord's 4096-char limit
CONCURRENCY = 5             # simultaneous API requests
USE_DISPLAY_NAME_FALLBACK = True  # if a user has no linked profile, try their server nickname

MESSAGES_FILE = Path(__file__).parent / "leaderboard_messages.json"


# ---------- remember which message is the leaderboard ----------
def _load(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def get_leaderboard_message_id(guild_id: int) -> Optional[int]:
    return _load(MESSAGES_FILE).get(str(guild_id))


def set_leaderboard_message_id(guild_id: int, message_id: int) -> None:
    data = _load(MESSAGES_FILE)
    data[str(guild_id)] = message_id
    MESSAGES_FILE.write_text(json.dumps(data, indent=2))


# ---------- API ----------
async def fetch_player(session: aiohttp.ClientSession, sem: asyncio.Semaphore, identifier: str) -> Optional[dict]:
    """GET a player profile by player_id (digits) or player_name."""
    params = {"ladder_type": LADDER_TYPE}
    if str(identifier).isdigit():
        params["player_id"] = identifier
    else:
        params["player_name"] = identifier

    async with sem:
        try:
            async with session.get(
                f"{API_BASE}/ladderplayer.php",
                params=params,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    if data.get("status") != "success" or not data.get("results"):
        return None
    return data["results"][0]


async def _lookup(session, sem, guild: discord.Guild, user_id: int, lounge: Optional[str]) -> Optional[dict]:
    identifier = lounge
    if identifier is None and USE_DISPLAY_NAME_FALLBACK:
        member = guild.get_member(user_id)
        identifier = member.display_name if member else None
    if identifier is None:
        return None

    player = await fetch_player(session, sem, identifier)
    if player is None:
        return None
    return {
        "discord_id": user_id,
        "name": player["player_name"],
        "mmr": player["current_mmr"],
        "lr": player["current_lr"],
        "division": player.get("current_division", ""),
    }


# ---------- the function main.py calls ----------
async def build_leaderboard(guild: discord.Guild) -> Optional[discord.Embed]:
    """Returns the leaderboard embed for a server, sorted by LR, or None if nobody is tracked."""
    profiles = get_tracked_profiles(guild.id)  # {discord_id: ladder player_id or None}
    if not profiles:
        return None

    sem = asyncio.Semaphore(CONCURRENCY)
    async with aiohttp.ClientSession() as session:
        results = await asyncio.gather(
            *(_lookup(session, sem, guild, uid, lounge) for uid, lounge in profiles.items())
        )

    entries = sorted((e for e in results if e), key=lambda e: e["lr"], reverse=True)

    embed = discord.Embed(
        title=f"{guild.name} Leaderboard",
        color=discord.Color.gold(),
        timestamp=datetime.now(timezone.utc),
    )
    if not entries:
        embed.description = "No ladder profiles found yet. Use `/addme` with your player ID or name to link yours."
        return embed

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = []
    for i, e in enumerate(entries[:MAX_ROWS], start=1):
        rank = medals.get(i, f"`#{i}`")
        div = f" · {e['division']}" if e["division"] else ""
        lines.append(f"{rank} **{e['name']}** (<@{e['discord_id']}>) — LR **{e['lr']:,}** · MMR {e['mmr']:,}{div}")

    embed.description = "\n".join(lines)
    footer = f"{len(entries)} ranked, {len(profiles) - len(entries)} not found"
    if len(entries) > MAX_ROWS:
        footer += f" (top {MAX_ROWS} shown)"
    embed.set_footer(text=footer + " · Updates every 10 minutes")
    return embed


# Kept so `load_extension("leaderboard")` in main.py still works; this module adds no commands now.
async def setup(bot: commands.Bot):
    pass