import asyncio
import json
from pathlib import Path
from typing import Optional

import aiohttp
import discord

from leaderboard import fetch_player, CONCURRENCY, USE_DISPLAY_NAME_FALLBACK
from member_list import get_tracked_profiles

# ---------- settings ----------
ONLY_GAINERS = True  # True: only announce when the passer's own LR went up (not when the other player dropped)
MAX_NAMES = 5        # list at most this many passed players by name, then "and N more"
LR_FILE = Path(__file__).parent / "rank_pass.json"

# File format: each player's LR at the last check, per server
# {"<guild_id>": {"<discord_user_id>": 4869}}


# ---------- persistence ----------
def _load() -> dict:
    if not LR_FILE.exists():
        return {}
    try:
        text = LR_FILE.read_text().strip()
        return json.loads(text) if text else {}
    except json.JSONDecodeError:
        LR_FILE.replace(LR_FILE.with_suffix(".json.bak"))
        print("rank_pass.json was unreadable; moved it to rank_pass.json.bak")
        return {}


def _save(data: dict) -> None:
    tmp = LR_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(LR_FILE)


def count_saved_lrs(guild_id: Optional[int] = None) -> int:
    """Number of Discord IDs in rank_pass.json (one server, or all servers if no ID given)."""
    data = _load()
    if guild_id is not None:
        return len(data.get(str(guild_id), {}))
    return sum(len(users) for users in data.values())


# ---------- the pass rule ----------
def find_passes(old: dict[int, int], new: dict[int, int]) -> dict[int, list[int]]:
    """
    Returns {passer_id: [ids of players they passed]}.
    A passes B when A was below B at the last check and is strictly above B now.
    Ties never count, and players missing from either check are ignored.
    """
    common = [uid for uid in new if uid in old]
    passes: dict[int, list[int]] = {}
    for a in common:
        if ONLY_GAINERS and new[a] <= old[a]:
            continue
        for b in common:
            if a != b and old[a] < old[b] and new[a] > new[b]:
                passes.setdefault(a, []).append(b)
    return passes


def _join_names(names: list[str], extra: int) -> str:
    if extra > 0:
        return ", ".join(names) + f" and {extra} more"
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


# ---------- API ----------
async def _fetch(session, sem, guild: discord.Guild, user_id: int, lounge: Optional[str]) -> Optional[dict]:
    identifier = lounge
    if identifier is None and USE_DISPLAY_NAME_FALLBACK:
        member = guild.get_member(user_id)
        identifier = member.display_name if member else None
    if identifier is None:
        return None
    return await fetch_player(session, sem, identifier)


# ---------- the function main.py calls ----------
async def check_passes(guild: discord.Guild) -> list[str]:
    """
    Looks up every tracked player's LR, compares it with the last check, saves the new
    LRs, and returns one message per player who passed someone.
    """
    profiles = get_tracked_profiles(guild.id)
    if not profiles:
        return []

    sem = asyncio.Semaphore(CONCURRENCY)
    async with aiohttp.ClientSession() as session:
        players = await asyncio.gather(
            *(_fetch(session, sem, guild, uid, lounge) for uid, lounge in profiles.items())
        )

    new_lr: dict[int, int] = {}
    names: dict[int, str] = {}
    for uid, player in zip(profiles, players):
        if player is None or player.get("current_lr") is None:
            continue
        new_lr[uid] = player["current_lr"]
        names[uid] = discord.utils.escape_markdown(player["player_name"])

    data = _load()
    old_lr = {int(uid): lr for uid, lr in data.get(str(guild.id), {}).items()}

    messages: list[str] = []
    if old_lr:  # first run only records a baseline, so nothing is announced
        passes = find_passes(old_lr, new_lr)

        ranking = sorted(new_lr, key=lambda uid: (-new_lr[uid], uid))
        rank_of = {uid: i for i, uid in enumerate(ranking, start=1)}

        for passer in sorted(passes, key=lambda uid: rank_of[uid]):
            passed = sorted(passes[passer], key=lambda uid: new_lr[uid], reverse=True)
            shown = [f"**{names[uid]}**" for uid in passed[:MAX_NAMES]]
            extra = len(passed) - MAX_NAMES
            messages.append(
                f"🔼 **{names[passer]}** passed {_join_names(shown, extra)} "
                f"and is now **#{rank_of[passer]}** (LR {new_lr[passer]:,})"
            )

    data[str(guild.id)] = {str(uid): lr for uid, lr in new_lr.items()}
    _save(data)
    return messages