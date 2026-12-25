"""Offline self-test: Twitch and Kick campaigns with the same name stay independent.

Run: .venv\\\\Scripts\\\\python.exe scripts\\\\selftest_platform_scoping.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import actions, auth, state
from dropdeck.config import Config, parse_watch_name, scoped_watch_name
from dropdeck.miner import Miner, State
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


def _fixtures():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    cfg = Config.load()
    cfg.data["watchlist"] = []
    cfg.save()
    for platform in (Platform.TWITCH, Platform.KICK):
        path = auth.session_path(platform)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    for platform, cid, minutes in ((Platform.TWITCH, "tw-1", 0), (Platform.KICK, "ki-1", 30)):
        store.upsert_campaign(Campaign(
            platform=platform, campaign_id=cid, name="Rustmas 2026", slug="rustmas",
            ends_at="2027-01-07T19:00:00Z",
            rewards=[Reward(reward_id=cid + "-r", name="Sleigh",
                            minutes_required=60, minutes_mined=minutes)],
            channels=[Channel(platform=platform, campaign_id=cid, login="purpluu", live=True)],
        ))
    return store, cfg


class FakeEngine:
    name = "fake"

    def __init__(self, mode="auto"):
        pass

    def start(self, platform, login):
        return None

    def stop(self):
        return None

    def healthy(self):
        return True

    def challenged(self):
        return None


class FakeChecker:
    def __init__(self):
        self.calls = []

    def is_live(self, platform, login):
        self.calls.append((platform.value, login))
        return True


def test_scoped_watch_and_unwatch_only_affects_one_platform():
    store, cfg = _fixtures()
    assert scoped_watch_name("kick", "Rustmas 2026") == "kick:Rustmas 2026"
    assert parse_watch_name("kick:Rustmas 2026") == ("kick", "Rustmas 2026")
    assert parse_watch_name("Rustmas 2026") == (None, "Rustmas 2026")

    actions.run_action(store, cfg, {"action": "watch", "name": "Rustmas 2026",
                                   "platform": "kick"})
    assert cfg.is_watched("Rustmas 2026", "rustmas", "kick") is True
    assert cfg.is_watched("Rustmas 2026", "rustmas", "twitch") is False
    snap = state.snapshot(store, cfg, Miner(store, cfg, engine_factory=FakeEngine))
    kick = next(c for c in snap["campaigns"] if c["platform"] == "kick")
    twitch = next(c for c in snap["campaigns"] if c["platform"] == "twitch")
    assert kick["watched"] is True and twitch["watched"] is False

    actions.run_action(store, cfg, {"action": "unwatch", "name": "Rustmas 2026",
                                   "platform": "kick"})
    assert cfg.watchlist == []
    store.close()
    print("  ok  test_scoped_watch_and_unwatch_only_affects_one_platform")


def test_unwatching_one_platform_of_a_shared_entry_keeps_the_other():
    store, cfg = _fixtures()
    cfg.data["watchlist"] = ["Rustmas 2026"]  # legacy shared entry
    cfg.save()
    actions.run_action(store, cfg, {"action": "unwatch", "name": "Rustmas 2026",
                                   "platform": "twitch"})
    assert cfg.platform_watchlist("kick") == ["Rustmas 2026"], cfg.platform_watchlist("kick")
    assert cfg.platform_watchlist("twitch") == [], cfg.platform_watchlist("twitch")
    assert cfg.data.get("watchlist") == []
    assert cfg.is_watched("Rustmas 2026", "rustmas", "kick") is True
    assert cfg.is_watched("Rustmas 2026", "rustmas", "twitch") is False
    store.close()
    print("  ok  test_unwatching_one_platform_of_a_shared_entry_keeps_the_other")


def test_kick_miner_uses_kick_campaign_and_kick_live_check():
    store, cfg = _fixtures()
    cfg.data["watchlist"] = ["Rustmas 2026"]
    cfg.save()
    checker = FakeChecker()
    miner = Miner(store, cfg, checker=checker, engine_factory=FakeEngine,
                  platform_filter=Platform.KICK)
    status = miner.tick()
    assert status.state is State.WATCHING, status
    assert miner.campaign_id == "ki-1"
    assert checker.calls and all(p == "kick" for p, _ in checker.calls), checker.calls
    # Subsequent health ticks must keep using the Kick campaign and Kick liveness.
    for _ in range(5):
        status = miner.tick()
        assert status.state is State.WATCHING, status
    assert miner._current_campaign("Rustmas 2026").campaign_id == "ki-1"
    miner.refresh_progress("ki-1", 45)
    kick = next(c for c in store.campaigns() if c.platform is Platform.KICK)
    twitch = next(c for c in store.campaigns() if c.platform is Platform.TWITCH)
    assert kick.rewards[0].minutes_mined == 45
    assert twitch.rewards[0].minutes_mined == 0
    miner.stop_watching("test done")
    store.close()
    print("  ok  test_kick_miner_uses_kick_campaign_and_kick_live_check")


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL PLATFORM SCOPING TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
