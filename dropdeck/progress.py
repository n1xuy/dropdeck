"""Progress reconciliation: the platform's numbers always win.

Local minutes exist so the UI moves and so a stall is detectable; every displayed percentage and
every claim decision is checked against these server reads.
"""

from __future__ import annotations

from typing import Any

from .clients import KickClient, KickError, TwitchClient, TwitchError
from .models import Platform
from .store import Store


def _twitch_minutes(inventory: dict[str, Any]) -> tuple[dict[tuple[str, str], int], set[str]]:
    """{(campaignId, dropId): minutes} and the set of claimed benefit ids."""
    user = (inventory.get("data") or {}).get("currentUser") or {}
    inv = user.get("inventory") or {}
    minutes: dict[tuple[str, str], int] = {}
    for campaign in inv.get("dropCampaignsInProgress") or []:
        campaign_id = campaign.get("id")
        if not campaign_id:
            continue
        for drop in campaign.get("timeBasedDrops") or []:
            drop_id = drop.get("id")
            if not drop_id:
                continue
            self_block = drop.get("self") or {}
            minutes[(campaign_id, drop_id)] = int(self_block.get("currentMinutesWatched") or 0)
    claimed = set()
    for edge in ((inv.get("earnedDropRewards") or {}).get("edges") or []):
        node = edge.get("node") or {}
        if str(node.get("status", "")).upper() == "CLAIMED":
            item_id = (node.get("item") or {}).get("id")
            if item_id:
                claimed.add(str(item_id))
    return minutes, claimed


def _kick_minutes(payload: Any) -> dict[str, int]:
    out: dict[str, int] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            drop_id = node.get("drop_id") or node.get("reward_id") or node.get("id")
            units = node.get("units") or node.get("earned_units") or node.get("progress")
            if isinstance(drop_id, str) and isinstance(units, (int, float)):
                out[drop_id] = int(units)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return out


def verify(store: Store, twitch: TwitchClient | None = None, kick: KickClient | None = None) -> dict[str, Any]:
    summary: dict[str, Any] = {"twitch": 0, "kick": 0, "errors": []}

    if twitch is not None:
        try:
            inventory, _dashboard = twitch.dashboard()
            minutes, claimed = _twitch_minutes(inventory)
            updated = 0
            for campaign in store.campaigns(Platform.TWITCH):
                for reward in campaign.rewards:
                    server_minutes = minutes.get((campaign.campaign_id, reward.reward_id))
                    if server_minutes is None:
                        continue
                    if server_minutes != reward.minutes_mined:
                        store.set_reward_progress(
                            Platform.TWITCH, campaign.campaign_id, reward.reward_id, server_minutes
                        )
                        updated += 1
                    if reward.image_url and reward.image_url in claimed and not reward.claimed_at:
                        store.mark_claimed(Platform.TWITCH, campaign.campaign_id, reward.reward_id)
            summary["twitch"] = updated
            store.decide(Platform.TWITCH, "progress_sync", {"rewards_updated": updated})
        except TwitchError as exc:
            summary["errors"].append(f"twitch: {exc}")

    if kick is not None:
        try:
            payload = kick.progress()
            minutes = _kick_minutes(payload)
            updated = 0
            for campaign in store.campaigns(Platform.KICK):
                for reward in campaign.rewards:
                    server_minutes = minutes.get(reward.reward_id)
                    if server_minutes is None:
                        continue
                    if server_minutes != reward.minutes_mined:
                        store.set_reward_progress(
                            Platform.KICK, campaign.campaign_id, reward.reward_id, server_minutes
                        )
                        updated += 1
            summary["kick"] = updated
            store.decide(Platform.KICK, "progress_sync", {"rewards_updated": updated})
        except KickError as exc:
            summary["errors"].append(f"kick: {exc}")

    return summary
