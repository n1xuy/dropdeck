"""Offline self-test: batch claiming, claim policy and guard settings validation.

Run: .venv\\Scripts\\python.exe scripts\\selftest_batch_claim.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import actions, claim
from dropdeck.config import Config
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


class FakeClient:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def claim(self, campaign_id: str, reward_id: str) -> bool:
        self.calls.append((campaign_id, reward_id))
        return True


def _fixture():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    cfg = Config.load()
    cfg.data["watchlist"] = []
    store.upsert_campaign(Campaign(
        platform=Platform.KICK, campaign_id="c1", name="Rustmas", slug="rust",
        ends_at="2027-01-07T19:00:00Z",
        rewards=[
            Reward(reward_id="r1", name="Sleigh", minutes_required=60, minutes_mined=60),
            Reward(reward_id="r2", name="Lamp", minutes_required=60, minutes_mined=60),
        ],
        channels=[Channel(platform=Platform.KICK, campaign_id="c1", login="oilrats", live=True)],
    ))
    return store, cfg


def test_batch_claim_claims_all_and_skips_never():
    store, cfg = _fixture()
    client = FakeClient()
    results = claim.execute(store, cfg, {Platform.KICK: client}, approve_ask=True)
    assert len(results) == 2
    assert all(r["outcome"] == "claimed" for r in results), results
    assert set(client.calls) == {("c1", "r1"), ("c1", "r2")}
    assert len(store.campaigns()[0].ready_rewards) == 0
    store.close()
    print("  ok  test_batch_claim_claims_all_and_skips_never")


def test_claim_policy_auto_ask_never():
    store, cfg = _fixture()
    client = FakeClient()
    cfg.data["policies"]["default"]["claims"] = "auto"
    results = claim.execute(store, cfg, {Platform.KICK: client})
    assert all(r["outcome"] == "claimed" for r in results)
    assert len(client.calls) == 2

    store, cfg = _fixture()
    client = FakeClient()
    cfg.data["policies"]["default"]["claims"] = "ask"
    results = claim.execute(store, cfg, {Platform.KICK: client})
    assert all(r["outcome"] == "pending" for r in results)
    assert client.calls == []

    store, cfg = _fixture()
    client = FakeClient()
    cfg.data["policies"]["default"]["claims"] = "never"
    results = claim.execute(store, cfg, {Platform.KICK: client})
    assert all(r["outcome"] == "skipped" for r in results)
    assert client.calls == []
    store.close()
    print("  ok  test_claim_policy_auto_ask_never")


def test_guard_and_claim_settings_validation():
    store, cfg = _fixture()
    out = actions.run_action(store, cfg, {"action": "settings", "values": {
        "guard.quiet_start": "23:00", "guard.quiet_end": "07:00",
        "guard.daily_minutes_limit": 120, "guard.stop_when_all_claimed": True,
        "guard.tab_reload_minutes": 30, "guard.memory_limit_mib": 700,
        "guard.notifications": False, "policies.default.claims": "auto",
    }})
    assert "quiet_start=23:00" in out
    assert cfg.guard["daily_minutes_limit"] == 120
    assert cfg.claims_policy == "auto"
    for bad in ({"guard.quiet_start": "25:00"}, {"guard.daily_minutes_limit": 9999},
                {"policies.default.claims": "maybe"}, {"guard.notifications": "abc"}):
        try:
            actions.run_action(store, cfg, {"action": "settings", "values": bad})
            raise AssertionError(f"expected ValueError for {bad}")
        except ValueError:
            pass
    store.close()
    print("  ok  test_guard_and_claim_settings_validation")


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL BATCH CLAIM TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
