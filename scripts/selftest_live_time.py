"""Offline self-test: the second-resolution watch clock.

Run: .venv\\Scripts\\python.exe scripts\\selftest_live_time.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck.config import Config
from dropdeck.miner import Miner, State
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.ui import format as ui_format
from dropdeck.ui import tui


class FakeEngine:
    name = "fake"

    def start(self, platform, login):
        return None

    def stop(self):
        return None

    def healthy(self):
        return True


def _fixtures(clock):
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    campaign = Campaign(
        platform=Platform.KICK,
        campaign_id="camp-1",
        name="Rustmas 2026",
        slug="rust",
        ends_at="2027-01-07T19:00:00Z",
        rewards=[Reward(reward_id="r1", name="Sleigh", minutes_required=600)],
        channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats", live=True)],
    )
    store.upsert_campaign(campaign)
    channel = campaign.channels[0]
    miner = Miner(store, Config.load(), engine_factory=lambda mode: FakeEngine(), clock=clock)
    return store, campaign, channel, miner


def test_watched_seconds_tracks_clock():
    now = [1000.0]
    store, campaign, channel, miner = _fixtures(lambda: now[0])
    miner.start_watching(campaign, channel)
    now[0] = 1252.0
    assert miner.watched_seconds() == 252
    miner.stop_watching("test")
    store.close()


def test_watched_seconds_is_none_when_idle():
    now = [5.0]
    store, _campaign, _channel, miner = _fixtures(lambda: now[0])
    assert miner.watched_seconds() is None
    assert miner.status.state is State.IDLE
    store.close()


def test_watched_seconds_never_negative():
    now = [1000.0]
    store, campaign, channel, miner = _fixtures(lambda: now[0])
    miner.start_watching(campaign, channel)
    now[0] = 900.0  # clock moved backwards
    assert miner.watched_seconds() == 0
    miner.stop_watching("test")
    store.close()


def test_watching_since_resets_on_new_session():
    now = [100.0]
    store, campaign, channel, miner = _fixtures(lambda: now[0])
    miner.start_watching(campaign, channel)
    now[0] = 400.0
    assert miner.watched_seconds() == 300
    miner.stop_watching("test")
    miner.start_watching(campaign, channel)
    assert miner.watched_seconds() == 0
    miner.stop_watching("test")
    store.close()


def test_format_module_is_the_shared_implementation():
    assert ui_format.format_duration(581) == "9:41"
    assert ui_format.format_duration(-5) == "0:00"
    assert tui.format_duration is ui_format.format_duration


def test_format_span_shows_seconds_and_days():
    assert ui_format.format_span(90) == "1:30:00"
    assert ui_format.format_span(60) == "1:00:00"
    assert ui_format.format_span(0) == "0:00"
    assert ui_format.format_span(1440) == "1d 00:00"
    assert ui_format.format_span(14996) == "10d 09:56"


def test_format_duration():
    assert tui.format_duration(0) == "0:00"
    assert tui.format_duration(7) == "0:07"
    assert tui.format_duration(581) == "9:41"
    assert tui.format_duration(3723) == "1:02:03"


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL LIVE TIME TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
