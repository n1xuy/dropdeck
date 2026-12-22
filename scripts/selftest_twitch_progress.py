"""Offline self-test: Twitch campaign/reward discovery (claimed, claimable, filters, pruning).

Run: .venv\\Scripts\\python.exe scripts\\selftest_twitch_progress.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import discover, paths
from dropdeck.config import Config
from dropdeck.models import Campaign, Platform, Reward
from dropdeck.store import Store


def _drop(drop_id: str, benefit_id: str, name: str, required: int = 60,
          start: str = "2026-12-10T00:00:00Z", end: str = "2027-01-10T00:00:00Z") -> dict:
    return {
        "id": drop_id, "name": name, "requiredMinutesWatched": required,
        "startAt": start, "endAt": end,
        "benefitEdges": [{"benefit": {"id": benefit_id, "name": name}}],
    }


class FakeTwitchClient:
    def __init__(self) -> None:
        self.live_calls: list[str] = []

    def dashboard(self):
        inventory = {
            "data": {"currentUser": {"inventory": {
                "dropCampaignsInProgress": [{
                    "id": "c1",
                    "timeBasedDrops": [{"id": "d1", "self": {
                        "currentMinutesWatched": 30, "isClaimed": False}}],
                }],
                "gameEventDropsConnection": {"edges": [
                    {"node": {"id": "ben-old", "lastAwardedAt": "2025-01-01T00:00:00Z"}},
                    {"node": {"id": "ben-in", "lastAwardedAt": "2026-12-20T00:00:00Z"}},
                ]},
                "earnedDropRewards": {"edges": [
                    {"node": {"status": "CLAIMED", "campaign": {"id": "c1"},
                              "group": {"id": "d2"}, "item": {"id": "ben2"}}},
                    {"node": {"status": "CLAIMABLE", "campaign": {"id": "c1"},
                              "group": {"id": "d3"}, "item": {"id": "ben3"}}},
                ]},
            }}},
        }
        dashboard = {"data": {"currentUser": {"dropCampaigns": [
            {"id": "c1", "name": "Camp One", "status": "ACTIVE",
             "self": {"isAccountConnected": False}},
            {"id": "c2", "name": "Camp Two", "status": "ACTIVE"},
            {"id": "gone", "name": "Ended", "status": "EXPIRED"},
        ]}}}
        return inventory, dashboard

    def campaign_details(self, ids, batch_size=8):
        details = {
            "c1": {
                "id": "c1", "name": "Camp One",
                "game": {"id": "g1", "displayName": "Game One", "slug": "game-one"},
                "startAt": "2026-12-01T00:00:00Z", "endAt": "2027-01-01T00:00:00Z",
                "allow": {"channels": None},
                "timeBasedDrops": [
                    _drop("d1", "ben1", "In Progress"),
                    _drop("d2", "ben2", "Already Claimed"),
                    _drop("d3", "ben3", "Claimable Now"),
                    _drop("d4", "ben-old", "Old Claim Reused"),
                    _drop("d5", "ben-in", "Claimed This Window"),
                ],
            },
            "c2": {
                "id": "c2", "name": "Camp Two",
                "game": {"id": "g2", "displayName": "Game Two", "slug": "game-two"},
                "startAt": "2026-12-01T00:00:00Z", "endAt": "2027-01-01T00:00:00Z",
                "allow": {"channels": []},
                "timeBasedDrops": [_drop("x1", "ben-x", "Other Reward")],
            },
        }
        return {cid: details.get(cid, {}) for cid in ids}

    def channels_live(self, logins, batch_size=20):
        return {}

    def game_live_streams(self, slug, limit=30):
        self.live_calls.append(slug)
        if slug == "game-one":
            return [{"login": "streamer1", "display_name": "Streamer1", "viewers": 120,
                     "category": slug}]
        return []


def main() -> int:
    paths.CONFIG_PATH.unlink(missing_ok=True)
    store = Store(Path(tempfile.mkdtemp()) / "twitch.db")
    # a stale campaign from an earlier refresh must be pruned
    store.upsert_campaign(Campaign(
        platform=Platform.TWITCH, campaign_id="stale", name="Old Campaign", slug="old",
        rewards=[Reward(reward_id="r", name="Old", minutes_required=10)],
    ))
    cfg = Config.load()
    cfg.data["watchlist"] = ["Camp One"]
    client = FakeTwitchClient()
    campaigns = discover._build_twitch_campaigns(client, store, cfg)
    names = sorted(c.name for c in campaigns)
    print("campaigns:", names, "| live calls:", client.live_calls)
    assert names == ["Camp One", "Camp Two"], names
    assert "stale" not in {c.campaign_id for c in store.campaigns(Platform.TWITCH)}

    camp = next(c for c in campaigns if c.campaign_id == "c1")
    rewards = {r.name: r for r in camp.rewards}
    print("rewards:", {k: (v.minutes_mined, bool(v.claimed_at), v.is_ready)
                        for k, v in rewards.items()})
    assert rewards["In Progress"].minutes_mined == 30 and not rewards["In Progress"].claimed_at
    assert rewards["Already Claimed"].claimed_at and rewards["Already Claimed"].is_claimed
    assert rewards["Claimable Now"].is_ready and not rewards["Claimable Now"].claimed_at
    assert not rewards["Old Claim Reused"].claimed_at, \
        "an old claim outside the drop window must not mark a new drop claimed"
    assert rewards["Claimed This Window"].claimed_at
    assert all(r.minutes_mined == r.minutes_required
               for r in camp.rewards if r.is_claimed), "claimed rewards show 100%"
    print("channels (watched):", [(c.login, c.live) for c in camp.channels])
    assert [(c.login, c.live) for c in camp.channels] == [("streamer1", True)]

    other = next(c for c in campaigns if c.campaign_id == "c2")
    assert other.channels == [], "unwatched campaigns skip channel discovery"
    assert "game-two" not in client.live_calls, "no directory lookup for unwatched campaigns"
    store.close()
    print("\nALL TWITCH PROGRESS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
