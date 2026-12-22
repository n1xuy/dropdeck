"""Channel selection: score every candidate, explain every rejection.

Rules are data, not vibes: each rule contributes a weight and a reason, so `drops why`
can show exactly why a channel won and why another lost.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import Policy
from .models import Campaign, Channel, Platform, utcnow
from .store import Store

# escalating cooldown ladder, minutes
COOLDOWN_LADDER = (3, 10, 30, 60, 180)


@dataclass
class Verdict:
    channel: Channel
    score: float = 0.0
    accepted: bool = True
    reasons: list[str] = field(default_factory=list)

    def add(self, weight: float, reason: str) -> None:
        self.score += weight
        self.reasons.append(f"{weight:+.0f} {reason}")


def cooldown_minutes(strikes: int) -> int:
    if strikes <= 0:
        return COOLDOWN_LADDER[0]
    return COOLDOWN_LADDER[min(strikes - 1, len(COOLDOWN_LADDER) - 1)]


def penalize(store: Store, platform: Platform, login: str, reason: str) -> int:
    """Persist an escalating cooldown and return the minutes applied."""
    row = store.conn.execute(
        "SELECT strikes FROM cooldowns WHERE platform=? AND login=?", (platform.value, login)
    ).fetchone()
    strikes = (row["strikes"] if row else 0) + 1
    minutes = cooldown_minutes(strikes)
    store.set_cooldown(platform, login, minutes, reason)
    return minutes


def rank(campaign: Campaign, store: Store, policy: Policy,
         prefer: str | None = None) -> tuple[list[Verdict], list[Verdict]]:
    """Returns (accepted ranked best-first, rejected with reasons)."""
    accepted: list[Verdict] = []
    rejected: list[Verdict] = []

    for channel in campaign.channels:
        verdict = Verdict(channel=channel)

        if not channel.eligible:
            verdict.accepted = False
            verdict.reasons.append(f"rejected: {channel.reject_reason or 'not eligible for this campaign'}")
            rejected.append(verdict)
            continue

        if not channel.live:
            # Watching an offline channel earns nothing; skip it instead of ranking it last.
            verdict.accepted = False
            verdict.reasons.append(
                f"rejected: not live ({channel.reject_reason})" if channel.reject_reason
                else "rejected: not live"
            )
            rejected.append(verdict)
            continue

        until = store.cooldown_until(campaign.platform, channel.login)
        if until and until > utcnow():
            verdict.accepted = False
            verdict.reasons.append(f"cooling down until {until:%H:%M} ({channel.login})")
            rejected.append(verdict)
            continue

        strikes_row = store.conn.execute(
            "SELECT strikes FROM cooldowns WHERE platform=? AND login=?",
            (campaign.platform.value, channel.login),
        ).fetchone()
        strikes = strikes_row["strikes"] if strikes_row else 0

        verdict.add(50, "live")

        if channel.viewers > 0:
            verdict.add(min(10.0, math.log10(1 + channel.viewers) * 3), f"{channel.viewers:,} viewers (stability)")

        if strikes:
            verdict.add(-10.0 * strikes, f"{strikes} previous cooldown(s)")

        if policy.pin and policy.pin.lower() == channel.login.lower():
            verdict.add(1000, "pinned by policy")

        if prefer and prefer.lower() == channel.login.lower():
            verdict.add(30, "mined successfully last time")

        accepted.append(verdict)

    accepted.sort(key=lambda v: v.score, reverse=True)
    rejected.sort(key=lambda v: v.channel.login)
    return accepted, rejected


def choose(campaign: Campaign, store: Store, policy: Policy,
           prefer: str | None = None) -> tuple[Channel | None, list[Verdict], list[Verdict]]:
    accepted, rejected = rank(campaign, store, policy, prefer)
    if not accepted:
        return None, accepted, rejected
    if policy.channel_mode == "pin" and policy.pin:
        for verdict in accepted:
            if verdict.channel.login.lower() == policy.pin.lower():
                return verdict.channel, accepted, rejected
        return None, accepted, rejected
    return accepted[0].channel, accepted, rejected


def last_mined(store: Store, platform: Platform, campaign_id: str) -> str | None:
    row = store.conn.execute(
        "SELECT channel FROM sessions WHERE platform=? AND campaign_id=? ORDER BY id DESC LIMIT 1",
        (platform.value, campaign_id),
    ).fetchone()
    return row["channel"] if row else None
