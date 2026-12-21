"""Offline self-test: when `drops run` uses the Textual app versus the plain dashboard.

Run: .venv\\Scripts\\python.exe scripts\\selftest_tui_launch.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck.config import Config
from dropdeck.miner import Miner
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.ui.app import stop_mining_if_needed, use_tui


class FakeEngine:
    name = "fake"

    def start(self, platform, login):
        return None

    def stop(self):
        return None

    def healthy(self):
        return True


def test_use_tui_requires_a_terminal_and_no_plain_flag():
    assert use_tui(plain=False, is_tty=True) is True
    assert use_tui(plain=True, is_tty=True) is False
    assert use_tui(plain=False, is_tty=False) is False
    assert use_tui(plain=True, is_tty=False) is False


def test_use_tui_is_never_used_for_once():
    assert use_tui(plain=False, is_tty=True, once=True) is False


def test_stop_mining_if_needed_stops_an_open_session():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    campaign = Campaign(
        platform=Platform.KICK, campaign_id="c1", name="Rustmas 2026", slug="rust",
        ends_at="2027-01-07T19:00:00Z",
        rewards=[Reward(reward_id="r1", name="Sleigh", minutes_required=60)],
        channels=[Channel(platform=Platform.KICK, campaign_id="c1", login="oilrats", live=True)],
    )
    store.upsert_campaign(campaign)
    cfg = Config.load()
    miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine())
    miner.start_watching(campaign, campaign.channels[0])
    stop_mining_if_needed(miner)
    assert miner.status.state.value == "Idle"
    open_rows = store.conn.execute("SELECT COUNT(*) n FROM sessions WHERE ended_at IS NULL").fetchone()["n"]
    assert open_rows == 0, open_rows
    store.close()


def test_stop_mining_if_needed_is_a_no_op_when_idle():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    miner = Miner(store, Config.load(), engine_factory=lambda mode: FakeEngine())
    stop_mining_if_needed(miner)
    assert miner.status.state.value == "Idle"
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL TUI LAUNCH TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
