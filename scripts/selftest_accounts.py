"""Offline self-test: account identity parsing and display rows.

Run: .venv\\Scripts\\python.exe scripts\\selftest_accounts.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck import accounts
from dropdeck.clients.kick import KickClient
from dropdeck.models import Platform
from dropdeck.store import Store


def test_kick_username_reads_identity():
    assert accounts.kick_username({"data": {"identity": {"username": "axiomten"}}}) == "axiomten"


def test_kick_username_missing_is_none():
    assert accounts.kick_username({"data": {"unavailable": []}}) is None
    assert accounts.kick_username({}) is None
    assert accounts.kick_username({"data": {"identity": {"username": "   "}}}) is None


def test_twitch_username():
    assert accounts.twitch_username({"login": "ace"}) == "ace"
    assert accounts.twitch_username({}) is None


def test_account_rows_use_question_mark_when_unknown():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, None, "")
    assert accounts.account_rows(store) == [("Kick", "?")]
    store.close()


def test_account_rows_show_known_username():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, "axiomten", "")
    assert accounts.account_rows(store) == [("Kick", "axiomten")]
    store.close()


def test_whoami_swallows_lookup_failure():
    client = KickClient.__new__(KickClient)  # skip __init__ (no session needed)

    def boom(url):
        raise RuntimeError("403")

    client._get = boom
    assert client.whoami() is None


def test_config_defaults_are_not_shared():
    """Mutating one Config's nested data must never touch DEFAULT_CONFIG or other instances."""
    from dropdeck.config import Config, DEFAULT_CONFIG
    c = Config()
    c.data["accounts"]["kick"]["enabled"] = False
    assert DEFAULT_CONFIG["accounts"]["kick"]["enabled"] is True, "global default polluted"
    fresh = Config()
    assert fresh.platform_enabled("kick") is True, "new instance inherited the mutation"
    # a load() whose override does not mention accounts must still get fresh defaults
    c2 = Config({"watchlist": ["x"]})
    assert c2.platform_enabled("kick") is True
    print("  ok  test_config_defaults_are_not_shared")


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL ACCOUNTS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
