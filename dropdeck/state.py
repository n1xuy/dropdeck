"""A plain-dict snapshot of everything a view needs.

The TUI, the terminal and the web page all read this shape, so behaviour cannot fork.
Nothing here prints or touches the network.
"""

from __future__ import annotations

from typing import Any

from .accounts import session_present
from .config import Config, MINER_SETTING_KEYS
from .guard import today_stats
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
        "watched": bool(cfg.is_watched(campaign.name, campaign.slug,
                                       campaign.platform.value, campaign.app_connected)),
        "connected": campaign.app_connected,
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
    guard = cfg.guard
    return {
        "engine": cfg.engine,
        "watch_mode": cfg.watch_mode,
        "ui": {"theme": cfg.ui_theme},
        "accounts": {
            "twitch": cfg.platform_enabled("twitch"),
            "kick": cfg.platform_enabled("kick"),
        },
        "miner": {key: cfg.miner.get(key) for key in MINER_SETTING_KEYS},
        "guard": {key: guard.get(key) for key in (
            "enabled", "quiet_start", "quiet_end", "daily_minutes_limit",
            "stop_when_all_claimed", "tab_reload_minutes", "memory_limit_mib",
            "notifications", "language",
        )},
        "claims_policy": cfg.claims_policy,
    }


def _diagnostics(store: Store, cfg: Config, resolved: dict[Platform, Miner],
                 paused_reason: str | None) -> dict[str, Any]:
    """Plain-language checks that explain why progress is (or isn't) moving."""
    checks: list[dict[str, Any]] = []
    campaigns = store.campaigns()
    watchlist = cfg.watchlist
    signed_in = {p.value: session_present(p) for p in Platform}
    for platform in Platform:
        key = platform.value
        checks.append({
            "code": "auth", "platform": key, "ok": signed_in[key],
            "detail": "signed in" if signed_in[key] else "not signed in",
        })
        checks.append({
            "code": "enabled", "platform": key, "ok": cfg.platform_enabled(key),
            "detail": "enabled" if cfg.platform_enabled(key) else "disabled",
        })
    watched = [c for c in campaigns if cfg.is_watched(c.name, c.slug, c.platform.value,
                                                      c.app_connected)]
    active = [c for c in watched if not c.is_expired and c.has_progress_to_make]
    connected = sum(1 for c in active if c.app_connected is True)
    mode_text = {"manual": "manual", "connected": "connected games",
                 "all": "all games (connected first)"}.get(cfg.watch_mode, cfg.watch_mode)
    checks.append({
        "code": "watchlist", "ok": bool(active),
        "detail": (f"{len(active)} active campaign(s) in {mode_text} "
                   f"({connected} connected, priority: {', '.join(cfg.game_priority) or 'ending soon'})") if active
                  else "no active watched campaign needs minutes",
    })
    ending_soon = [c for c in active if c.ends_in_hours() is not None and c.ends_in_hours() <= 24]
    if ending_soon:
        checks.append({
            "code": "ending_soon", "ok": True,
            "detail": f"{len(ending_soon)} active campaign(s) end within 24h",
        })
    ready = sum(len(c.ready_rewards) for c in watched)
    if ready:
        checks.append({"code": "ready_claims", "ok": False,
                       "detail": f"{ready} reward(s) ready to claim"})
    for platform, miner in resolved.items():
        if miner.status.detail:
            checks.append({
                "code": "miner_detail", "platform": platform.value,
                "ok": miner.status.state.value == "Watching",
                "detail": miner.status.detail,
            })
    if paused_reason:
        checks.append({"code": "paused", "ok": False, "detail": paused_reason})
    recent_errors = [
        {"ts": str(r["ts"])[11:19], "platform": r["platform"], "kind": r["kind"],
         "detail": str(r["detail"])[:160]}
        for r in store.conn.execute(
            "SELECT ts, platform, kind, detail FROM decisions WHERE kind IN "
            "('engine_error','engine_unhealthy','refresh_failed','tick_error','stall_abandon',"
            "'engine_challenged','claim_failed','heartbeat_fallback') ORDER BY id DESC LIMIT 8"
        ).fetchall()
    ]
    return {
        "checks": checks,
        "recent_errors": recent_errors,
        "ready_claims": ready,
        "paused_reason": paused_reason or "",
        "today": today_stats(store),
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
             auth: dict[str, Any] | None = None,
             guard_state: dict[str, Any] | None = None,
             backups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    signed_in = {platform.value: session_present(platform) for platform in Platform}
    resolved = _normalize_miners(miners)
    paused = (guard_state or {}).get("reason") or None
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
        "excluded": list(cfg.excluded),
        "game_priority": list(cfg.game_priority),
        "watch_mode": cfg.watch_mode,
        "miners": {platform.value: _miner_section(resolved.get(platform), platform)
                   for platform in Platform},
        "campaigns": campaigns,
        "decisions": _decisions(store),
        "settings": _settings(cfg),
        "auth": auth or {"platform": None, "state": "idle", "message": ""},
        "guard": guard_state or {},
        "diagnostics": _diagnostics(store, cfg, resolved, paused),
        "backups": backups if backups is not None else [],
    }
