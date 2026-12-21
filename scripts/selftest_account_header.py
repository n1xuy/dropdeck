"""Offline self-test: the accounts header line for the TUI.

Run: .venv\\Scripts\\python.exe scripts\\selftest_account_header.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import accounts, auth
from dropdeck.config import Config
from dropdeck.models import Platform
from dropdeck.store import Store


def test_header_names_the_signed_in_account():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, "axiomten", "")
    path = auth.session_path(Platform.KICK)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    line = accounts.header_line(store, Config.load())
    assert "kick = axiomten" in line, line
    assert "twitch = not signed in" in line, line
    store.close()


def test_header_without_session_says_not_signed_in():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, "axiomten", "")
    auth.session_path(Platform.KICK).unlink(missing_ok=True)
    line = accounts.header_line(store, Config.load())
    assert "kick = not signed in" in line, line
    store.close()


def test_header_never_prints_none():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.TWITCH, None, "")
    line = accounts.header_line(store, Config.load())
    assert "None" not in line and "?" not in line, line
    store.close()


def test_header_marks_disabled_platforms():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, "axiomten", "")
    auth.session_path(Platform.KICK).write_text("{}", encoding="utf-8")
    cfg = Config.load()
    cfg.data["accounts"]["kick"]["enabled"] = False
    line = accounts.header_line(store, cfg)
    assert "(disabled)" in line, line
    store.close()


def test_header_keeps_a_fixed_platform_order():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    line = accounts.header_line(store, Config.load())
    assert line.index("twitch") < line.index("kick"), line
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL ACCOUNT HEADER TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
