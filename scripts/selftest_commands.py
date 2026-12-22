"""Offline self-test: the run-shell command parser and dispatcher.

Run: .venv\\Scripts\\python.exe scripts\\selftest_commands.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())  # never touch the real config

from dropdeck.config import Config
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.ui import commands


def _fixtures():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK,
            campaign_id="camp-1",
            name="Rustmas 2026",
            slug="rust",
            ends_at="2027-01-07T19:00:00Z",
            rewards=[Reward(reward_id="r1", name="Christmas Sleigh Box", minutes_required=60)],
            channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats",
                              live=True, viewers=2400)],
        )
    )
    return store, Config.load()


def test_parse_command_normalises():
    assert commands.parse_command("  Games  ") == ("games", [])
    assert commands.parse_command("channels rust") == ("channels", ["rust"])
    assert commands.parse_command("watch Rustmas 2026") == ("watch", ["Rustmas 2026"])
    assert commands.parse_command("") == ("", [])


def test_quit_stops_the_loop():
    store, cfg = _fixtures()
    keep, _out = commands.run_command(store, cfg, "quit")
    assert keep is False
    keep, _out = commands.run_command(store, cfg, "exit")
    assert keep is False
    keep, _out = commands.run_command(store, cfg, "q")
    assert keep is False
    store.close()


def test_blank_line_is_silent():
    store, cfg = _fixtures()
    keep, out = commands.run_command(store, cfg, "   ")
    assert keep is True and out == ""
    store.close()


def test_unknown_command_keeps_running():
    store, cfg = _fixtures()
    keep, out = commands.run_command(store, cfg, "nonsense")
    assert keep is True and "unknown" in str(out).lower()
    store.close()


def test_missing_argument_is_a_usage_message():
    store, cfg = _fixtures()
    for verb in ("channels", "why", "watch", "unwatch"):
        keep, out = commands.run_command(store, cfg, verb)
        assert keep is True, verb
        assert "usage" in str(out).lower(), (verb, out)
    store.close()


def test_no_matching_campaign_is_a_message_not_a_crash():
    store, cfg = _fixtures()
    keep, out = commands.run_command(store, cfg, "channels nothing-matches")
    assert keep is True and "no campaign" in str(out).lower()
    store.close()


def test_watch_adds_to_watchlist():
    store, cfg = _fixtures()
    keep, _out = commands.run_command(store, cfg, "watch Rustmas 2026")
    assert keep is True
    assert cfg.is_watched("Rustmas 2026")
    keep, _out = commands.run_command(store, cfg, "unwatch Rustmas 2026")
    assert keep is True
    assert not cfg.is_watched("Rustmas 2026")
    store.close()


def test_is_watched_ignores_spaces_hyphens_and_case():
    _store, cfg = _fixtures()
    cfg.data["watchlist"] = ["return of the king"]
    assert cfg.is_watched("ROTK X KICK December", "return-of-the-king")
    assert cfg.is_watched("return_of_the_king", None)
    cfg.data["watchlist"] = ["RUSTMAS 2026"]
    assert cfg.is_watched("Rustmas 2026", "rust")
    assert not cfg.is_watched("Sunset Drop", "grand-theft-auto-vi")


def test_reports_render_without_error():
    store, cfg = _fixtures()
    for line in ("help", "status", "accounts", "games", "log", "plan", "channels rust", "why rust"):
        keep, out = commands.run_command(store, cfg, line)
        assert keep is True, line
        assert out not in ("", None), line
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL COMMANDS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
