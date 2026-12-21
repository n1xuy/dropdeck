"""Offline self-test: Kick campaigns with no explicit channel list (rule = "watch any
channel in the category") must discover live channels from the category livestreams API.

Run: .venv\\Scripts\\python.exe scripts/selftest_kick_discovery.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck import discover, select
from dropdeck.config import Policy
from dropdeck.models import Platform
from dropdeck.store import Store


class FakeKickClient:
    """Stands in for KickClient with the same methods discover.py calls."""

    def campaigns(self):
        return [
            {
                "id": "camp-1",
                "name": "Rustmas 2026",
                "status": "active",
                "category": {"id": 13, "slug": "rust", "name": "Rust"},
                "channels": [],
                "rewards": [{"id": "r1", "name": "Sleigh Box", "required_units": 60}],
            }
        ]

    def progress(self):
        return {}

    def category_livestreams(self, category_id, limit=40):
        assert int(category_id) == 13, f"wrong category id: {category_id}"
        return [
            {"viewer_count": 2400, "category": {"slug": "rust"},
             "channel": {"slug": "oilrats", "username": "oilrats"}},
            {"viewer_count": 180, "category": {"slug": "rust"},
             "channel": {"slug": "moamen99", "username": "moamen99"}},
        ]

    def channel(self, slug):
        raise AssertionError("liveness re-check not expected with check_live=False")


def main() -> int:
    tmp = Path(tempfile.mkdtemp()) / "test.db"
    store = Store(tmp)

    campaigns = discover._build_kick_campaigns(FakeKickClient(), store, check_live=False)
    assert len(campaigns) == 1
    campaign = campaigns[0]
    logins = sorted(ch.login for ch in campaign.channels)
    print("discovered channels:", logins)
    assert logins == ["moamen99", "oilrats"], f"expected category live channels, got {logins}"
    viewers = {ch.login: ch.viewers for ch in campaign.channels}
    assert viewers == {"oilrats": 2400, "moamen99": 180}, viewers
    assert all(ch.live for ch in campaign.channels)

    loaded = store.campaign(Platform.KICK, "camp-1")
    chosen, _, _ = select.choose(loaded, store, Policy(mode="ask", claims="ask"))
    print("chosen:", chosen.login if chosen else None)
    assert chosen and chosen.login == "oilrats"

    store.close()
    print("\nALL KICK DISCOVERY TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
