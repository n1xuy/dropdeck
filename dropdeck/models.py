"""Domain models shared by every provider and by the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class Platform(str, Enum):
    TWITCH = "twitch"
    KICK = "kick"

    @property
    def label(self) -> str:
        return "Twitch" if self is Platform.TWITCH else "Kick"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


@dataclass
class Reward:
    reward_id: str
    name: str
    minutes_required: int
    minutes_mined: int = 0
    claimed_at: str | None = None
    image_url: str | None = None

    @property
    def pct(self) -> float:
        if self.minutes_required <= 0:
            return 100.0
        return max(0.0, min(100.0, 100.0 * self.minutes_mined / self.minutes_required))

    @property
    def is_claimed(self) -> bool:
        return self.claimed_at is not None

    @property
    def is_ready(self) -> bool:
        return not self.is_claimed and self.minutes_mined >= self.minutes_required > 0

    @property
    def minutes_left(self) -> int:
        return max(0, self.minutes_required - self.minutes_mined)


@dataclass
class Channel:
    platform: Platform
    campaign_id: str
    login: str
    display_name: str | None = None
    live: bool = False
    viewers: int = 0
    category: str | None = None
    eligible: bool = True
    reject_reason: str | None = None
    checked_at: str | None = None


@dataclass
class Campaign:
    platform: Platform
    campaign_id: str
    name: str
    game_name: str | None = None
    game_id: str | None = None
    slug: str | None = None
    starts_at: str | None = None
    ends_at: str | None = None
    status: str = "active"
    rewards: list[Reward] = field(default_factory=list)
    channels: list[Channel] = field(default_factory=list)
    updated_at: str | None = None
    connect_url: str | None = None
    # True = game account linked (or no linking needed); False = not linked yet.
    # None = platform did not report it; callers treat that as linked.
    app_connected: bool | None = True

    def key(self) -> str:
        return f"{self.platform.value}:{self.campaign_id}"

    @property
    def active_reward(self) -> Reward | None:
        """The reward we should be mining right now."""
        for reward in self.rewards:
            if not reward.is_claimed and reward.minutes_left > 0:
                return reward
        return None

    @property
    def ready_rewards(self) -> list[Reward]:
        return [r for r in self.rewards if r.is_ready]

    @property
    def has_progress_to_make(self) -> bool:
        return self.active_reward is not None

    @property
    def pct(self) -> float:
        return self.active_reward.pct if self.active_reward else 100.0

    @property
    def minutes_left(self) -> int:
        return self.active_reward.minutes_left if self.active_reward else 0

    def ends_in_hours(self) -> float | None:
        ends = parse_ts(self.ends_at)
        if ends is None:
            return None
        return (ends - utcnow()).total_seconds() / 3600.0

    @property
    def is_expired(self) -> bool:
        hours = self.ends_in_hours()
        return hours is not None and hours <= 0
