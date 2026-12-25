"""Claiming, under explicit consent.

Policy per campaign: claims = auto | ask | never.
  auto  -> claim as soon as the platform says the reward is ready
  ask   -> record it as pending and show it in the UI; nothing is sent until you run `drops claim --yes`
  never -> never claim for this campaign
Every attempt (and its result) is written to the decisions table.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .config import Config
from .models import Campaign, Platform, Reward
from .store import Store
from .models import utcnow
from datetime import timedelta


class ClaimClient(Protocol):
    def claim(self, campaign_id: str, reward_id: str) -> bool: ...


@dataclass
class ClaimAction:
    platform: Platform
    campaign_id: str
    campaign_name: str
    reward_id: str
    reward_name: str
    mode: str
    endpoint: str
    connect_url: str | None = None
    app_connected: bool = True

    def describe(self) -> str:
        return (f"{self.platform.label} {self.campaign_name} -> {self.reward_name} "
                f"[{self.mode}] via {self.endpoint}")


ENDPOINT = {
    Platform.TWITCH: "POST gql.twitch.tv/gql #DropsPage_ClaimDropRewards",
    Platform.KICK: "POST web.kick.com/api/v1/drops/claim",
}


def pending_actions(store: Store, cfg: Config) -> list[ClaimAction]:
    """Every reward that is ready to claim right now, with the policy that governs it."""
    actions: list[ClaimAction] = []
    for campaign in store.campaigns():
        if not campaign.ready_rewards:
            continue
        policy = cfg.policy_for(campaign.name, campaign.slug)
        for reward in campaign.ready_rewards:
            actions.append(
                ClaimAction(
                    platform=campaign.platform,
                    campaign_id=campaign.campaign_id,
                    campaign_name=campaign.name,
                    reward_id=reward.reward_id,
                    reward_name=reward.name,
                    mode=policy.claims,
                    endpoint=ENDPOINT[campaign.platform],
                    connect_url=campaign.connect_url,
                    app_connected=campaign.app_connected,
                )
            )
    return actions


def execute(
    store: Store,
    cfg: Config,
    clients: dict[Platform, ClaimClient],
    only_campaign: str | None = None,
    only_reward: str | None = None,
    approve_ask: bool = False,
    only_modes: tuple[str, ...] | None = None,
    retry_cooldown_s: float = 0,
) -> list[dict]:
    """Runs the claims the policy permits. Returns one result dict per action."""
    results: list[dict] = []
    for action in pending_actions(store, cfg):
        if only_campaign and only_campaign.lower() not in action.campaign_name.lower():
            continue
        if only_reward and only_reward != action.reward_id:
            continue
        if only_modes is not None and action.mode not in only_modes:
            continue
        if retry_cooldown_s and _failed_recently(store, action, retry_cooldown_s):
            continue

        if action.mode == "never":
            store.decide(action.platform, "claim_skipped",
                         {"reward": action.reward_name, "why": "policy=never"},
                         campaign_id=action.campaign_id)
            results.append({"action": action, "outcome": "skipped", "detail": "policy never"})
            continue

        if not action.app_connected:
            blocked_before = store.conn.execute(
                "SELECT 1 FROM decisions WHERE kind='claim_blocked' AND platform=? "
                "AND detail LIKE ? LIMIT 1",
                (action.platform.value, f"%{action.reward_id}%"),
            ).fetchone()
            if blocked_before is None:
                store.decide(action.platform, "claim_blocked",
                             {"reward": action.reward_name, "reward_id": action.reward_id,
                              "connect_url": action.connect_url},
                             campaign_id=action.campaign_id)
            where = action.connect_url or "the platform's connections page"
            results.append({"action": action, "outcome": "blocked",
                            "detail": f"connect your account at {where}"})
            continue

        if action.mode == "ask" and not approve_ask:
            store.decide(action.platform, "claim_pending",
                         {"reward": action.reward_name, "why": "policy=ask, awaiting approval"},
                         campaign_id=action.campaign_id)
            results.append({"action": action, "outcome": "pending", "detail": "needs --yes"})
            continue

        client = clients.get(action.platform)
        if client is None:
            results.append({"action": action, "outcome": "unavailable", "detail": "no session"})
            store.decide(action.platform, "claim_unavailable",
                         {"reward": action.reward_name, "why": "no authenticated session"},
                         campaign_id=action.campaign_id)
            continue

        try:
            ok = client.claim(action.campaign_id, action.reward_id)
        except Exception as exc:
            ok = False
            detail = f"{type(exc).__name__}: {exc}"
        else:
            detail = "claimed" if ok else "platform refused"

        if ok:
            store.mark_claimed(action.platform, action.campaign_id, action.reward_id)
            store.decide(action.platform, "claim_ok",
                         {"reward": action.reward_name, "reward_id": action.reward_id},
                         campaign_id=action.campaign_id)
            results.append({"action": action, "outcome": "claimed", "detail": detail})
        else:
            store.decide(action.platform, "claim_failed",
                         {"reward": action.reward_name, "reward_id": action.reward_id,
                          "detail": detail},
                         campaign_id=action.campaign_id)
            results.append({"action": action, "outcome": "failed", "detail": detail})
    return results


def _failed_recently(store: Store, action: ClaimAction, cooldown_s: float) -> bool:
    since = (utcnow() - timedelta(seconds=cooldown_s)).isoformat()
    row = store.conn.execute(
        "SELECT 1 FROM decisions WHERE kind='claim_failed' AND platform=? AND ts >= ? "
        "AND detail LIKE ? LIMIT 1",
        (action.platform.value, since, f"%{action.reward_id}%"),
    ).fetchone()
    return row is not None


def ready_summary(store: Store) -> list[tuple[Campaign, Reward]]:
    out = []
    for campaign in store.campaigns():
        for reward in campaign.ready_rewards:
            out.append((campaign, reward))
    return out
