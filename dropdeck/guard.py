"""Human-friendly guardrails and a plain-language daily summary.

All decisions are local and reversible: quiet hours, a daily watch cap, stopping when every
watched campaign is done, periodic tab refresh and an optional Chrome memory ceiling.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .models import utcnow

CallableClock = Any  # clock: () -> float (time.time or a test clock)


def _local_now(clock: CallableClock) -> datetime:
    """Convert a clock reading to local time; fall back to wall clock for fake clocks
    whose values are outside Windows' supported timestamp range."""
    try:
        return datetime.fromtimestamp(clock()).astimezone()
    except (OSError, OverflowError, ValueError):
        return datetime.now().astimezone()


def _today_start_iso(clock: CallableClock) -> str:
    local = _local_now(clock)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(timezone.utc).isoformat()


def _parse_seconds(value: str | None) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        hour, minute = text.split(":", 1)
        h, m = int(hour), int(minute)
    except (ValueError, TypeError):
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return float(h * 3600 + m * 60)


def in_quiet_hours(guard: dict[str, Any], clock: CallableClock = time.time) -> bool:
    start = _parse_seconds(guard.get("quiet_start"))
    end = _parse_seconds(guard.get("quiet_end"))
    if start is None or end is None:
        return False
    now = _local_now(clock)
    seconds = now.hour * 3600 + now.minute * 60 + now.second
    if start <= end:
        return start <= seconds < end
    return seconds >= start or seconds < end  # crosses midnight


def _delta_seconds(start: str, end: str | None, now_iso: str) -> int:
    def parse(v: str) -> datetime:
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
    try:
        a = parse(start)
        b = parse(end or now_iso)
        if b.tzinfo is None:
            b = b.replace(tzinfo=timezone.utc)
        if a.tzinfo is None:
            a = a.replace(tzinfo=timezone.utc)
        return max(0, int((b - a).total_seconds()))
    except (ValueError, TypeError):
        return 0


def today_stats(store: Any, clock: CallableClock = time.time) -> dict[str, int]:
    """Watched time, claimed rewards and error count since local midnight."""
    since = _today_start_iso(clock)
    now_iso = utcnow().isoformat()
    rows = store.conn.execute(
        "SELECT started_at, ended_at FROM sessions WHERE started_at >= ?", (since,)
    ).fetchall()
    watched = sum(_delta_seconds(r["started_at"], r["ended_at"], now_iso) for r in rows)
    claims = store.conn.execute(
        "SELECT COUNT(*) AS n FROM decisions WHERE kind='claim_ok' AND ts >= ?", (since,)
    ).fetchone()["n"]
    errors = store.conn.execute(
        "SELECT COUNT(*) AS n FROM decisions WHERE kind IN "
        "('engine_error','engine_unhealthy','refresh_failed','tick_error','stall_abandon',"
        "'engine_challenged') AND ts >= ?", (since,)
    ).fetchone()["n"]
    return {
        "watched_seconds": watched,
        "claimed": int(claims),
        "errors": int(errors),
        "sessions": len(rows),
    }


def all_watched_done(store: Any, cfg: Any) -> bool:
    """True when nothing on the watchlist still needs minutes (or the watchlist is empty)."""
    watchlist = cfg.watchlist
    if cfg.watch_mode == "manual" and not watchlist:
        return True
    for campaign in store.campaigns():
        if cfg.is_watched(campaign.name, campaign.slug, campaign.platform.value,
                          campaign.app_connected):
            if not campaign.is_expired and campaign.has_progress_to_make:
                return False
    return True


def pause_reason(cfg: Any, store: Any, clock: CallableClock = time.time) -> str | None:
    guard = cfg.guard
    if not guard.get("enabled", True):
        return None
    if in_quiet_hours(guard, clock):
        return "quiet_hours"
    limit = int(guard.get("daily_minutes_limit") or 0)
    if limit > 0 and today_stats(store, clock)["watched_seconds"] >= limit * 60:
        return "daily_limit"
    if guard.get("stop_when_all_claimed") and all_watched_done(store, cfg):
        return "all_done"
    return None


class Guard:
    """Tracks notification deduplication and reports guard state to the service."""

    def __init__(self) -> None:
        self._seen: set[str] = set()
        self.paused_reason: str | None = None
        self.last_browser_mib: int = 0

    def should_notify(self, key: str) -> bool:
        if key in self._seen:
            return False
        if len(self._seen) > 500:
            self._seen.clear()
        self._seen.add(key)
        return True

    def evaluate(self, cfg: Any, store: Any, browser_stats: dict[str, Any],
                 clock: CallableClock = time.time) -> dict[str, Any]:
        reason = pause_reason(cfg, store, clock)
        self.paused_reason = reason
        self.last_browser_mib = int(browser_stats.get("mib") or 0)
        limit = int(cfg.guard.get("memory_limit_mib") or 0)
        stats = today_stats(store, clock)
        return {
            "paused": reason is not None,
            "reason": reason or "",
            "summary": stats,
            "browser": browser_stats,
            "memory_reload": bool(
                limit > 0 and self.last_browser_mib > limit and reason is None
            ),
            "daily_limit": limit,
            "tab_reload_minutes": int(cfg.guard.get("tab_reload_minutes") or 0),
        }
