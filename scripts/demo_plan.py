"""Dry-run demo: `drops plan` against a seeded throwaway database (no network, no login).

Run: .venv\\Scripts\\python.exe scripts/demo_plan.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP = Path(tempfile.mkdtemp())
os.environ["DROPDECK_HOME"] = str(TMP)

from dropdeck import paths
from dropdeck.cli import main as cli_main
from dropdeck.config import Config
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


def main() -> int:
    store = Store(paths.DB_PATH)
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="c1", name="Rustmas 2026", slug="rust",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[
                Reward(reward_id="r1", name="Rust AK skin", minutes_required=120, minutes_mined=41),
                Reward(reward_id="r2", name="Hoodie", minutes_required=240, minutes_mined=0),
            ],
            channels=[
                Channel(platform=Platform.KICK, campaign_id="c1", login="oilrats", live=True, viewers=2410),
                Channel(platform=Platform.KICK, campaign_id="c1", login="moamen99", live=True, viewers=180),
                Channel(platform=Platform.KICK, campaign_id="c1", login="afk_guy", live=False),
                Channel(platform=Platform.KICK, campaign_id="c1", login="valorant_pro", live=True,
                        viewers=900, eligible=False, reject_reason="category is valorant, campaign wants rust"),
            ],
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
    store.close()

    cfg = Config.load()
    cfg.data["watchlist"] = ["Rustmas 2026", "ROTK X KICK December"]
    cfg.data["policies"] = {
        "default": {"mode": "auto", "claims": "ask", "channel": {"mode": "auto", "pin": None}},
        "Rustmas 2026": {"mode": "auto", "claims": "auto", "channel": {"mode": "auto", "pin": None}},
    }
    cfg.save()

    return cli_main(["plan"])


if __name__ == "__main__":
    sys.exit(main())
