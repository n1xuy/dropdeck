"""A plain-dict snapshot of everything a view needs.

The TUI, the terminal and the web page all read this shape, so behaviour cannot fork.
Nothing here prints or touches the network.
"""

from __future__ import annotations

from typing import Any

from ..accounts import account_rows, session_present
from ..config import Config
from ..miner import Miner
from ..models import Campaign, Platform
from ..store import Store
from .format import format_duration, format_span

DECISION_LIMIT = 20


def _accounts(store: Store, cfg: Config, signed_in: dict[str, bool]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for label, name in account_rows(store):
        platform = label.lower()
        username = "not signed in" if name in ("?", "None", "") else name
        out.append(
            {
                "platform": platform,
                "label": label,
                "username": username,
                "signed_in": bool(signed_in.get(platform)),
                "enabled": cfg.platform_enabled(platform),
            }
        )
    return out


def _miner_section(miner: Miner) -> dict[str, Any]:
    status = miner.status
    seconds = miner.watched_seconds()
    return {
        "state": status.state.value,
        "campaign": status.campaign,
        "channel": status.channel,
        "detail": status.detail,
        "minutes_mined": int(status.minutes_mined),
        "elapsed_seconds": seconds,
        "elapsed_text": format_duration(seconds or 0),
        "total_text": format_span(int(status.minutes_mined)),
    }


def _reward(reward) -> dict[str, Any]:
    return {
        "id": reward.reward_id,
        "name": reward.name,
        "pct": int(round(reward.pct)),
        "claimed": bool(reward.is_claimed),
        "ready": bool(reward.is_ready),
        "minutes_mined": int(reward.minutes_mined),
        "minutes_required": int(reward.minutes_required),
        "left_text": format_span(reward.minutes_left),
    }


def _campaign(campaign: Campaign, cfg: Config) -> dict[str, Any]:
    return {
        "platform": campaign.platform.value,
        "name": campaign.name,
        "game": campaign.game_name,
        "watched": bool(cfg.is_watched(campaign.name, campaign.slug)),
        "pct": int(round(campaign.pct)),
        "minutes_left": int(campaign.minutes_left),
        "ends_in_hours": campaign.ends_in_hours(),
        "rewards": [_reward(reward) for reward in campaign.rewards],
    }


def _decisions(store: Store) -> list[dict[str, Any]]:
    return [
        {
            "ts": str(row["ts"])[11:19],
            "platform": row["platform"],
            "kind": row["kind"],
            "detail": str(row["detail"])[:160],
        }
        for row in store.decisions(DECISION_LIMIT)
    ]


def snapshot(store: Store, cfg: Config, miner: Miner) -> dict[str, Any]:
    signed_in = {platform.value: session_present(platform) for platform in Platform}
    return {
        "accounts": _accounts(store, cfg, signed_in),
        "engine": cfg.engine,
        "watchlist": list(cfg.watchlist),
        "miner": _miner_section(miner),
        "campaigns": [_campaign(campaign, cfg) for campaign in store.campaigns()],
        "decisions": _decisions(store),
    }


def render_text(output: object, width: int = 100) -> str:
    """Flatten a Rich renderable (what commands return) to plain text for the web page."""
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    from rich.console import Console

    console = Console(width=width, force_terminal=False, no_color=True)
    with console.capture() as capture:
        console.print(output)
    return capture.get()
