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


class ManyChannelsKickClient:
    """Campaign A has 60 channels; campaign B has one. The old global 30-login cap
    starved B completely, leaving its channel rows stale forever."""

    def __init__(self):
        self.checked: list[str] = []

    def campaigns(self):
        return [
            {
                "id": "camp-a", "name": "Campaign A", "status": "active",
                "category": {"id": 1, "slug": "rust", "name": "Rust"},
                "channels": [{"slug": f"chan{i}"} for i in range(60)],
                "rewards": [{"id": "ra", "name": "RA", "required_units": 60}],
            },
            {
                "id": "camp-b", "name": "Campaign B", "status": "active",
                "category": {"id": 2, "slug": "return-of-the-king", "name": "ROTK"},
                "channels": [{"slug": "moamen99"}],
                "rewards": [{"id": "rb", "name": "RB", "required_units": 60}],
            },
        ]

    def progress(self):
        return {}

    def category_livestreams(self, category_id, limit=40):
        return []

    def channel(self, slug):
        self.checked.append(slug)
        if slug == "moamen99":
            # streaming the wrong game (GTA VI) while the campaign wants ROTK
            return {"slug": slug, "user": {"username": "moamen99"},
                    "livestream": {"is_live": True, "viewer_count": 100,
                    "categories": [{"slug": "grand-theft-auto-vi", "name": "GTA VI"}]}}
        return {"slug": slug, "user": {"username": slug},
                "livestream": {"is_live": True, "viewer_count": 50,
                "categories": [{"slug": "rust", "name": "Rust"}]}}


def test_liveness_reaches_every_campaign_and_rejects_wrong_category():
    """Every campaign gets its channels checked (per-campaign budget, not one
    global cap), and a channel streaming another game is marked ineligible."""
    tmp = Path(tempfile.mkdtemp()) / "many.db"
    store = Store(tmp)
    fake = ManyChannelsKickClient()
    campaigns = discover._build_kick_campaigns(fake, store, check_live=True)
    print("live-checked logins:", len(fake.checked))
    assert "moamen99" in fake.checked, "campaign B's channel must still be checked"
    camp_b = store.campaign(Platform.KICK, "camp-b")
    chan = next(ch for ch in camp_b.channels if ch.login == "moamen99")
    print("camp-b channel:", chan.login, "eligible:", chan.eligible, "reason:", chan.reject_reason)
    assert chan.live is True, "it is live; only the category is wrong"
    assert chan.eligible is False, "wrong-category channel must not be selectable"
    # campaign A's first channel is still checked too
    assert "chan0" in fake.checked
    store.close()
    print("  ok  test_liveness_reaches_every_campaign_and_rejects_wrong_category")


def main() -> int:
    test_liveness_reaches_every_campaign_and_rejects_wrong_category()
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

    class ConnectRequiredKickClient:
        def campaigns(self):
            return [{
                "id": "c-rotk", "name": "ROTK X KICK December", "status": "active",
                "category": {"id": 5, "slug": "return-of-the-king", "name": "ROTK"},
                "channels": [],
                "rewards": [{"id": "rw1", "name": "Kick Parachute", "required_units": 60}],
            }]

        def progress(self):
            return {"data": [{
                "id": "c-rotk", "name": "ROTK X KICK December",
                "connect_url": "https://rotk.app/connections/kick",
                "user_app_connected": False,
                "rewards": [{"id": "rw1", "required_units": 60, "progress": 0.5, "claimed": False}],
            }]}

        def category_livestreams(self, category_id, limit=40):
            return []

        def channel(self, slug):
            raise AssertionError("not expected with check_live=False")

    conn = discover._build_kick_campaigns(ConnectRequiredKickClient(), store, check_live=False)
    assert len(conn) == 1, conn
    assert conn[0].connect_url == "https://rotk.app/connections/kick", conn[0].connect_url
    assert conn[0].app_connected is False

    store.close()
    print("\nALL KICK DISCOVERY TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
