"""A plain-dict snapshot of everything a view needs.

The TUI, the terminal and the web page all read this shape, so behaviour cannot fork.
Nothing here prints or touches the network.
"""

from __future__ import annotations

from typing import Any

from .accounts import session_present
from .config import Config, MINER_SETTING_KEYS
from .miner import Miner, State
from .models import Campaign, Platform
from .store import Store
from .format import format_duration, format_span

DECISION_LIMIT = 20


def _accounts(store: Store, cfg: Config, signed_in: dict[str, bool]) -> list[dict[str, Any]]:
    """Always list both platforms so an unsigned one still has a Sign in button."""
    stored = {row["platform"]: row["display_name"] for row in store.accounts()}
    out: list[dict[str, Any]] = []
    for platform in Platform:
        name = stored.get(platform.value)
        username = "not signed in" if name in (None, "", "?", "None") else name
        out.append(
            {
                "platform": platform.value,
                "label": platform.label,
                "username": username,
                "signed_in": bool(signed_in.get(platform.value)),
                "enabled": cfg.platform_enabled(platform.value),
            }
        )
    return out


def _miner_section(miner: Miner | None, platform: Platform) -> dict[str, Any]:
    if miner is None:
        return {
            "platform": platform.value,
            "state": "Idle",
            "campaign": None,
            "channel": None,
            "detail": "not configured",
            "minutes_mined": 0,
            "elapsed_seconds": None,
            "elapsed_text": "0:00",
            "total_text": "0:00",
        }
    status = miner.status
    seconds = miner.watched_seconds()
    return {
        "platform": platform.value,
        "state": status.state.value,
        "campaign": status.campaign,
        "channel": status.channel,
        "detail": status.detail,
        "minutes_mined": int(status.minutes_mined),
        "elapsed_seconds": seconds,
        "elapsed_text": format_duration(seconds or 0),
        "total_text": format_span(int(status.minutes_mined)),
    }


def _reward(reward, live_age_s: float | None = None) -> dict[str, Any]:
    if reward.is_claimed or reward.is_ready:
        left_seconds = 0
    else:
        left_seconds = max(0, int(reward.minutes_left * 60 - (live_age_s or 0)))
    return {
        "id": reward.reward_id,
        "name": reward.name,
        "pct": int(round(reward.pct)),
        "claimed": bool(reward.is_claimed),
        "ready": bool(reward.is_ready),
        "minutes_mined": int(reward.minutes_mined),
        "minutes_required": int(reward.minutes_required),
        "left_text": format_span(reward.minutes_left),
        "left_seconds": left_seconds,
    }


def _campaign(campaign: Campaign, cfg: Config, live_age_s: float | None = None) -> dict[str, Any]:
    rewards = []
    for reward in campaign.rewards:
        age = None
        if live_age_s is not None:
            if campaign.platform is Platform.KICK:
                age = live_age_s
            elif campaign.active_reward is not None and reward.reward_id == campaign.active_reward.reward_id:
                age = live_age_s
        rewards.append(_reward(reward, age))
    return {
        "platform": campaign.platform.value,
        "name": campaign.name,
        "game": campaign.game_name,
        "watched": bool(cfg.is_watched(campaign.name, campaign.slug, campaign.platform.value)),
        "pct": int(round(campaign.pct)),
        "minutes_left": int(campaign.minutes_left),
        "ends_in_hours": campaign.ends_in_hours(),
        "connect_url": campaign.connect_url,
        "app_connected": bool(campaign.app_connected),
        "rewards": rewards,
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


def _settings(cfg: Config) -> dict[str, Any]:
    return {
        "engine": cfg.engine,
        "accounts": {
            "twitch": cfg.platform_enabled("twitch"),
            "kick": cfg.platform_enabled("kick"),
        },
        "miner": {key: cfg.miner.get(key) for key in MINER_SETTING_KEYS},
    }


def _normalize_miners(miners: Any) -> dict[Platform, Miner]:
    if isinstance(miners, dict):
        out: dict[Platform, Miner] = {}
        for key, value in miners.items():
            if value is None:
                continue
            platform = key if isinstance(key, Platform) else Platform(str(key))
            out[platform] = value
        return out
    platform = getattr(miners, "platform_filter", None) or Platform.KICK
    return {platform: miners}


def snapshot(store: Store, cfg: Config, miners: Any,
             auth: dict[str, Any] | None = None) -> dict[str, Any]:
    signed_in = {platform.value: session_present(platform) for platform in Platform}
    resolved = _normalize_miners(miners)
    live: dict[Platform, tuple[str | None, float]] = {}
    for platform, miner in resolved.items():
        if miner.status.state is State.WATCHING:
            age = miner.progress_age_s()
            if age is not None:
                live[platform] = (miner.status.campaign, age)
    campaigns = []
    for campaign in store.campaigns():
        info = live.get(campaign.platform)
        age = info[1] if info and info[0] == campaign.name else None
        campaigns.append(_campaign(campaign, cfg, age))
    return {
        "accounts": _accounts(store, cfg, signed_in),
        "engine": cfg.engine,
        "watchlist": list(cfg.watchlist),
        "watchlists": {p.value: cfg.platform_watchlist(p.value) for p in Platform},
        "miners": {platform.value: _miner_section(resolved.get(platform), platform)
                   for platform in Platform},
        "campaigns": campaigns,
        "decisions": _decisions(store),
        "settings": _settings(cfg),
        "auth": auth or {"platform": None, "state": "idle", "message": ""},
    }
