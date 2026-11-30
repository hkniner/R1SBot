import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import aiohttp
import discord

from leaderboard import fetch_player, CONCURRENCY, USE_DISPLAY_NAME_FALLBACK
from member_list import get_tracked_profiles

# ---------- settings ----------
PEAK_STEP = 150  # announce when a peak is at least this far above the last announced peak
PEAKS_FILE = Path(__file__).parent / "peak_ranks.json"

# File format: last *announced* peak per player, per server
# {"<guild_id>": {"<discord_user_id>": {"mmr": 8503, "lr": 4869}}}


# ---------- persistence ----------
def _load() -> dict:
    if not PEAKS_FILE.exists():
        return {}
    try:
        text = PEAKS_FILE.read_text().strip()
        return json.loads(text) if text else {}
    except json.JSONDecodeError:
        PEAKS_FILE.replace(PEAKS_FILE.with_suffix(".json.bak"))
        print("peak_ranks.json was unreadable; moved it to peak_ranks.json.bak")
        return {}


def _save(data: dict) -> None:
    tmp = PEAKS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(PEAKS_FILE)


def count_saved_peaks(guild_id: Optional[int] = None) -> int:
    """Number of Discord IDs in peak_ranks.json (one server, or all servers if no ID given)."""
    data = _load()
    if guild_id is not None:
        return len(data.get(str(guild_id), {}))
    return sum(len(users) for users in data.values())


# ---------- the peak rule ----------
def _check(stored: Optional[int], current: Optional[int]) -> tuple[Optional[int], bool]:
    """
    Compare a player's current peak against the last announced peak.
    Returns (new_baseline, should_announce).
    """
    if current is None or current < 0:      # -1 means "no events played yet"
        return stored, False
    if stored is None:                       # first time we see them: set a baseline, stay quiet
        return current, False
    if current < stored:                     # peak went down (e.g. a season reset): re-baseline
        return current, False
    if current >= stored + PEAK_STEP:        # 150+ above the last announced peak
        return current, True
    return stored, False                     # not far enough yet; keep the old baseline


# ---------- API ----------
async def _fetch(session, sem, guild: discord.Guild, user_id: int, lounge: Optional[str]) -> Optional[dict]:
    identifier = lounge
    if identifier is None and USE_DISPLAY_NAME_FALLBACK:
        member = guild.get_member(user_id)
        identifier = member.display_name if member else None
    if identifier is None:
        return None
    return await fetch_player(session, sem, identifier)


def _build_embed(user_id: int, player: dict, changes: dict) -> discord.Embed:
    embed = discord.Embed(
        title=f"New Peak: {player['player_name']}",
        description=f"<@{user_id}> hit a new peak!",
        color=discord.Color.green(),
        url=player.get("url"),
    )
    for label, (old, new) in changes.items():
        embed.add_field(name=f"Peak {label}", value=f"{old:,} → **{new:,}** (+{new - old:,})", inline=True)
    division = player.get("current_division")
    if division:
        embed.set_footer(text=f"Current division: {division}")
    if player.get("current_emblem"):
        embed.set_thumbnail(url=player["current_emblem"])
    return embed


def _format_rating(label: str, value: Optional[int], bold: bool) -> str:
    """'LR 4,869' (or 'LR –' if unknown), wrapped in ** ** when this rating just peaked."""
    shown = f"{label} {value:,}" if value is not None and value >= 0 else f"{label} –"
    return f"**{shown}**" if bold else shown


@dataclass
class PeakAnnouncement:
    text: str            # message text, with the player and the peaked rating(s) in bold
    embed: discord.Embed


# ---------- the function main.py calls ----------
async def check_peaks(guild: discord.Guild) -> list[PeakAnnouncement]:
    """
    Looks up every tracked player, compares their peak MMR/LR to the last announced
    peak, saves the new baselines, and returns one announcement (text + embed) per player
    who hit a new peak.
    """
    profiles = get_tracked_profiles(guild.id)
    if not profiles:
        return []

    sem = asyncio.Semaphore(CONCURRENCY)
    async with aiohttp.ClientSession() as session:
        players = await asyncio.gather(
            *(_fetch(session, sem, guild, uid, lounge) for uid, lounge in profiles.items())
        )

    data = _load()
    baselines = data.get(str(guild.id), {})
    embeds = []
    changed = False

    for uid, player in zip(profiles, players):
        if player is None:
            continue

        saved = baselines.get(str(uid), {})
        changes = {}
        new_saved = dict(saved)

        for label, key in (("LR", "lr"), ("MMR", "mmr")):
            current = player.get(f"peak_{key}")
            baseline, announce = _check(saved.get(key), current)
            if baseline is not None:
                new_saved[key] = baseline
            if announce:
                changes[label] = (saved[key], current)

        if new_saved != saved:
            baselines[str(uid)] = new_saved
            changed = True
        if changes:
            name = discord.utils.escape_markdown(player["player_name"])
            lr = _format_rating("LR", player.get("peak_lr"), "LR" in changes)
            mmr = _format_rating("MMR", player.get("peak_mmr"), "MMR" in changes)
            embeds.append(PeakAnnouncement(
                text=f"**{name}** hit a new peak! {lr} · {mmr}",
                embed=_build_embed(uid, player, changes),
            ))

    if changed:
        data[str(guild.id)] = baselines
        _save(data)
    return embeds