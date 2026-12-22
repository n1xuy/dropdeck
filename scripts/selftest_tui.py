"""Offline self-test: the Textual dashboard app, driven headless.

Run: .venv\\Scripts\\python.exe scripts\\selftest_tui.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from textual.widgets import DataTable, Input, RichLog, Static

from dropdeck import auth
from dropdeck.config import Config
from dropdeck.miner import Miner
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.ui.app import DropDeckApp


class FakeEngine:
    name = "fake"

    def start(self, platform, login):
        return None

    def stop(self):
        return None

    def healthy(self):
        return True


def _fixtures(now):
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    campaign = Campaign(
        platform=Platform.KICK,
        campaign_id="camp-1",
        name="Rustmas 2026",
        slug="rust",
        ends_at="2027-01-07T19:00:00Z",
        rewards=[
            Reward(reward_id="r1", name="Christmas Sleigh Box", minutes_required=60,
                   minutes_mined=60, claimed_at="server"),
            Reward(reward_id="r2", name="Gingerbread Furnace", minutes_required=180,
                   minutes_mined=90),
        ],
        channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats", live=True)],
    )
    store.upsert_campaign(campaign)
    store.upsert_account(Platform.KICK, "axiomten", "")
    auth.session_path(Platform.KICK).write_text("{}", encoding="utf-8")

    cfg = Config.load()
    cfg.data["watchlist"] = ["Rustmas 2026"]
    miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine(), clock=lambda: now[0])
    return store, cfg, miner, campaign, campaign.channels[0]


def _output_text(app) -> str:
    return "\n".join(line.text for line in app.query_one("#output", RichLog).lines)


async def _boot(app):
    return app.run_test(size=(120, 40))


def test_prompt_runs_a_command_into_the_output_log():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "help"
            await pilot.press("enter")
            await pilot.pause()
            assert "watch <name>" in _output_text(app), _output_text(app)
        store.close()
    asyncio.run(scenario())


def test_header_shows_the_account_line():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert "kick = axiomten" in str(app.query_one("#accounts", Static).content)
        store.close()
    asyncio.run(scenario())


def test_watch_line_shows_seconds_while_watching():
    async def scenario():
        now = [1000.0]
        store, cfg, miner, campaign, channel = _fixtures(now)
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            miner.start_watching(campaign, channel)
            app.refresh_view()
            assert "0:00 this channel" in str(app.query_one("#watch", Static).content)
        store.close()
    asyncio.run(scenario())


def test_watch_clock_resets_on_channel_switch():
    async def scenario():
        now = [1000.0]
        store, cfg, miner, campaign, channel = _fixtures(now)
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            miner.start_watching(campaign, channel)
            now[0] = 1100.0
            app.refresh_view()
            assert "1:40 this channel" in str(app.query_one("#watch", Static).content)
            miner.stop_watching("switch")
            miner.start_watching(campaign, channel)
            app.refresh_view()
            assert "0:00 this channel" in str(app.query_one("#watch", Static).content)
        store.close()
    asyncio.run(scenario())


def test_campaigns_table_lists_rewards():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            table = app.query_one("#campaigns", DataTable)
            assert table.row_count >= 1
        store.close()
    asyncio.run(scenario())


def test_usage_error_goes_to_the_log_not_the_crash():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "channels"
            await pilot.press("enter")
            await pilot.pause()
            assert "usage" in _output_text(app).lower()
        store.close()
    asyncio.run(scenario())


def test_quit_stops_the_app():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "quit"
            await pilot.press("enter")
            await pilot.pause()
        assert not app.is_running
        assert miner.status.state.value == "Idle"
        store.close()
    asyncio.run(scenario())


def test_app_refresh_keeps_textual_api():
    """`refresh` must stay Textual's own method, not the data-refresh callback."""
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        called = []
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600,
                          refresh=lambda: called.append(1))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.refresh(repaint=False)   # Textual calls this itself on blur/focus
            assert app.data_refresh is not None
            assert app.refresh != app.data_refresh
        store.close()
    asyncio.run(scenario())


def test_reward_left_column_shows_seconds():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            table = app.query_one("#campaigns", DataTable)
            cells = [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]
            lefts = [row[-1] for row in cells]
            # Gingerbread Furnace: 180 required, 90 mined -> 90 minutes -> H:MM:SS
            assert "1:30:00" in lefts, lefts
        store.close()
    asyncio.run(scenario())


def test_startup_log_shows_the_watchlist_and_engine():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            text = _output_text(app)
            assert "watchlist" in text.lower(), text
            assert "Rustmas 2026" in text, text
        store.close()
    asyncio.run(scenario())


def test_refresh_reports_what_it_fetched():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        seen = []
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600,
                          refresh=lambda: seen.append(1))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.refresh_data()
            await pilot.pause()
            assert seen == [1], seen
            text = _output_text(app).lower()
            assert "refresh" in text, text
            assert "campaign" in text, text
        store.close()
    asyncio.run(scenario())


def test_new_decisions_appear_in_the_log():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            store.decide(Platform.KICK, "watch_start", {"channel": "oilrats"})
            app.refresh_view()
            await pilot.pause()
            assert "oilrats" in _output_text(app), _output_text(app)
        store.close()
    asyncio.run(scenario())


def test_prompt_has_room_to_type():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            # region is the visible box; size excludes the input border
            assert app.query_one("#prompt", Input).region.height >= 5
        store.close()
    asyncio.run(scenario())


def test_renders_at_a_tiny_terminal():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(40, 12)) as pilot:
            await pilot.pause()
            assert app.query_one("#prompt", Input) is not None
        store.close()
    asyncio.run(scenario())


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL TUI TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
