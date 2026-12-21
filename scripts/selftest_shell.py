"""Offline self-test: the stdin line reader and the run-shell prompt hint.

Run: .venv\\Scripts\\python.exe scripts\\selftest_shell.py
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from rich.console import Console

from dropdeck.config import Config
from dropdeck.miner import Miner
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.ui import shell, tui


def _ui_fixtures():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK,
            campaign_id="camp-1",
            name="Rustmas 2026",
            slug="rust",
            ends_at="2027-01-07T19:00:00Z",
            rewards=[Reward(reward_id="r1", name="Sleigh", minutes_required=60)],
            channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats",
                              live=True)],
        )
    )
    cfg = Config.load()
    return store, cfg, Miner(store, cfg)


def test_reader_yields_lines_then_none():
    reader = shell.LineReader(io.StringIO("games\nquit\n"))
    reader.start()
    time.sleep(0.1)
    assert reader.poll() == "games"
    assert reader.poll() == "quit"
    assert reader.poll() is None
    reader.stop()


def test_reader_on_empty_stream_never_raises():
    reader = shell.LineReader(io.StringIO(""))
    reader.start()
    time.sleep(0.1)
    assert reader.poll() is None
    assert reader.poll() is None
    reader.stop()


def test_reader_strips_blank_lines():
    reader = shell.LineReader(io.StringIO("\n\nhelp\n"))
    reader.start()
    time.sleep(0.1)
    assert reader.poll() == "help"
    assert reader.poll() is None
    reader.stop()


def test_stop_is_idempotent():
    reader = shell.LineReader(io.StringIO(""))
    reader.start()
    reader.stop()
    reader.stop()
    assert reader.poll() is None


def test_render_shows_prompt_hint_when_shell_is_on():
    store, cfg, miner = _ui_fixtures()
    console = Console(record=True, width=140)
    console.print(tui.render(store, cfg, miner, hint=tui.PROMPT_HINT))
    text = console.export_text()
    assert "type a command (help)" in text, text
    store.close()


def test_render_has_no_hint_when_shell_is_off():
    store, cfg, miner = _ui_fixtures()
    console = Console(record=True, width=140)
    console.print(tui.render(store, cfg, miner))
    text = console.export_text()
    assert "type a command (help)" not in text, text
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL SHELL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
