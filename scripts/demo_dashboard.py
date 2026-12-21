"""Render the dashboard against a seeded throwaway database, so the layout can be checked
without any network or login.

Run: .venv\\Scripts\\python.exe scripts/demo_dashboard.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP = Path(tempfile.mkdtemp())
os.environ["DROPDECK_HOME"] = str(TMP)

from dropdeck.config import Config, DEFAULT_CONFIG
from dropdeck.miner import Miner, State
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.ui import tui
from rich.console import Console


def main() -> int:
    store = Store(TMP / "demo.db")
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="c1", name="Rustmas 2026", slug="rust",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[Reward(reward_id="r1", name="Rust AK skin", minutes_required=120, minutes_mined=41),
                     Reward(reward_id="r2", name="Hoodie", minutes_required=240, minutes_mined=0)],
            channels=[Channel(platform=Platform.KICK, campaign_id="c1", login="oilrats", live=True, viewers=2410)],
        )
    )
    store.upsert_campaign(
        Campaign(
            platform=Platform.TWITCH, campaign_id="c2", name="ROTK X KICK December", slug="rotk",
            ends_at="2026-12-23T00:00:00Z",
            rewards=[Reward(reward_id="d9", name="Mount", minutes_required=60, minutes_mined=60)],
            channels=[Channel(platform=Platform.TWITCH, campaign_id="c2", login="somechannel", live=True)],
        )
    )
    store.decide(Platform.KICK, "select", {"chosen": "oilrats", "accepted": [["oilrats", 60.0]]}, campaign_id="c1")
    store.decide(Platform.KICK, "watch_start", {"campaign": "Rustmas 2026", "channel": "oilrats", "engine": "browser"}, campaign_id="c1")
    store.decide(Platform.KICK, "channel_offline", {"channel": "moamen99", "cooldown_minutes": 3}, campaign_id="c1")

    data = dict(DEFAULT_CONFIG)
    data["watchlist"] = ["Rustmas 2026"]
    cfg = Config(data)
    miner = Miner(store, cfg)
    miner.status.state = State.WATCHING
    miner.status.campaign = "Rustmas 2026"
    miner.status.channel = "oilrats"
    miner.status.minutes_mined = 41
    miner.status.detail = "browser engine"

    Console(width=110).print(tui.render(store, cfg, miner))
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
