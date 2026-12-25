"""Offline self-test: web actions (watch/unwatch/settings/claim/sign_in/sign_out) and AuthFlow.

Run: .venv\\Scripts\\python.exe scripts\\selftest_actions.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import actions, auth, paths
from dropdeck.auth_flow import AuthFlow
from dropdeck.config import Config
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


def _fixtures(ready: bool = False):
    paths.CONFIG_PATH.unlink(missing_ok=True)   # fresh defaults per test
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK,
            campaign_id="camp-1",
            name="Rustmas 2026",
            slug="rust",
            ends_at="2027-01-07T19:00:00Z",
            rewards=[Reward(reward_id="r1", name="Sleigh", minutes_required=60,
                            minutes_mined=60 if ready else 0)],
            channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats",
                              live=True)],
        )
    )
    cfg = Config.load()
    cfg.data["watchlist"] = []
    return store, cfg


class FakeAuth:
    def __init__(self):
        self.started: list[str] = []

    def start(self, platform, timeout_s=1800):
        self.started.append(platform.value)
        return f"opening Chrome for {platform.label}"


def test_watchlists_are_per_platform():
    """Watching/unwatching a campaign on Kick must not touch the same-named Twitch campaign."""
    store, cfg = _fixtures()
    actions.run_action(store, cfg, {"action": "watch", "platform": "kick",
                                    "name": "Rustmas 2026"})
    actions.run_action(store, cfg, {"action": "watch", "platform": "twitch",
                                    "name": "Rustmas 2026"})
    assert cfg.is_watched("Rustmas 2026", None, "kick")
    assert cfg.is_watched("Rustmas 2026", None, "twitch")
    out = actions.run_action(store, cfg, {"action": "unwatch", "platform": "kick",
                                          "name": "Rustmas 2026"})
    print("  unwatch kick ->", out)
    assert not cfg.is_watched("Rustmas 2026", None, "kick"), "kick entry must be gone"
    assert cfg.is_watched("Rustmas 2026", None, "twitch"), "twitch entry must survive"
    reloaded = Config.load()
    assert not reloaded.is_watched("Rustmas 2026", None, "kick")
    assert reloaded.is_watched("Rustmas 2026", None, "twitch")
    store.close()
    print("  ok  test_watchlists_are_per_platform")


def test_set_platform_toggles():
    store, cfg = _fixtures()
    out = actions.run_action(store, cfg,
                             {"action": "set-platform", "platform": "kick", "enabled": False})
    assert cfg.platform_enabled("kick") is False
    assert "disabled" in out.lower(), out
    out = actions.run_action(store, cfg,
                             {"action": "set-platform", "platform": "twitch", "enabled": True})
    assert cfg.platform_enabled("twitch") is True
    assert "enabled" in out.lower(), out
    try:
        actions.run_action(store, cfg,
                           {"action": "set-platform", "platform": "youtube", "enabled": True})
        raise AssertionError("unknown platform must be rejected")
    except ValueError:
        pass
    # omitting "enabled" flips the server-side state
    before = cfg.platform_enabled("kick")
    actions.run_action(store, cfg, {"action": "set-platform", "platform": "kick"})
    assert cfg.platform_enabled("kick") is not before
    print("  ok  test_set_platform_toggles (flip)")
    store.close()
    print("  ok  test_set_platform_toggles")


def test_watch_and_unwatch_round_trip():
    store, cfg = _fixtures()
    out = actions.run_action(store, cfg, {"action": "watch", "name": "  ROTK X KICK December "})
    assert "ROTK X KICK December" in out
    assert "ROTK X KICK December" in cfg.watchlist
    out = actions.run_action(store, cfg, {"action": "unwatch", "name": "ROTK X KICK December"})
    assert cfg.watchlist == []
    assert "empty" in out
    store.close()


def test_watch_strips_quotes():
    store, cfg = _fixtures()
    actions.run_action(store, cfg, {"action": "watch", "name": '"Sunset Drop"'})
    assert cfg.watchlist == ["Sunset Drop"], cfg.watchlist
    store.close()


def test_settings_are_validated_and_saved():
    store, cfg = _fixtures()
    out = actions.run_action(store, cfg, {"action": "settings", "values": {
        "engine": "http",
        "miner.health_tick_s": 15,
        "accounts.twitch.enabled": False,
    }})
    assert "health_tick_s=15" in out
    reloaded = Config.load()
    assert reloaded.engine == "http"
    assert reloaded.miner["health_tick_s"] == 15
    assert reloaded.platform_enabled("twitch") is False
    assert reloaded.platform_enabled("kick") is True
    store.close()


def test_settings_reject_bad_values():
    store, cfg = _fixtures()
    for values in ({"engine": "selenium"}, {"engine": "browser"}, {"miner.health_tick_s": 1},
                   {"miner.health_tick_s": "abc"}, {"nope": 1}):
        try:
            actions.run_action(store, cfg, {"action": "settings", "values": values})
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {values}")
    assert Config.load().engine == "auto"
    store.close()


def test_claim_without_a_ready_reward_says_nothing_to_claim():
    store, cfg = _fixtures()
    assert "nothing to claim" in actions.run_action(store, cfg, {"action": "claim"})
    store.close()


def test_claim_with_ready_reward_reports_unavailable_without_a_session():
    store, cfg = _fixtures(ready=True)
    out = actions.run_action(store, cfg, {"action": "claim", "campaign": "Rustmas 2026",
                                          "reward_id": "r1"})
    assert "unavailable" in out.lower(), out
    store.close()


def test_sign_in_starts_the_flow():
    store, cfg = _fixtures()
    fake = FakeAuth()
    out = actions.run_action(store, cfg, {"action": "sign_in", "platform": "twitch"}, auth=fake)
    assert fake.started == ["twitch"]
    assert "twitch" in out.lower()
    store.close()


def test_sign_out_removes_the_session_file():
    store, cfg = _fixtures()
    path = auth.session_path(Platform.KICK)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    store.upsert_account(Platform.KICK, "axiomten", str(path))
    out = actions.run_action(store, cfg, {"action": "sign_out", "platform": "kick"})
    assert "signed out" in out.lower()
    assert not path.exists()
    row = store.accounts()[0]
    assert row["display_name"] is None
    store.close()


def test_unknown_action_raises():
    store, cfg = _fixtures()
    try:
        actions.run_action(store, cfg, {"action": "explode"})
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")
    store.close()


def _wait_state(flow: AuthFlow, wanted: str, seconds: float = 3.0) -> dict:
    deadline = time.time() + seconds
    while time.time() < deadline:
        status = flow.status()
        if status["state"] == wanted:
            return status
        time.sleep(0.02)
    raise AssertionError(f"auth state never became {wanted!r}: {flow.status()}")


def test_auth_flow_reaches_saved_and_reports_the_platform():
    flow = AuthFlow(runner=lambda platform, timeout: (Path("sess.json"), {"cookies": 4, "hashes": 2}))
    assert flow.status()["state"] == "idle"
    message = flow.start(Platform.TWITCH)
    assert "twitch" in message.lower()
    status = _wait_state(flow, "saved")
    assert status["platform"] == "twitch"
    assert "4 cookies" in status["message"]
    assert flow.take_saved() == "twitch"
    assert flow.take_saved() is None
    flow.clear()
    assert flow.status()["state"] == "idle"


def test_auth_flow_reports_a_failed_sign_in():
    def boom(platform, timeout):
        raise RuntimeError("no Chrome found")

    flow = AuthFlow(runner=boom)
    flow.start(Platform.KICK)
    status = _wait_state(flow, "error")
    assert "no Chrome found" in status["message"]
    assert flow.take_saved() is None


def test_refresh_errors_are_plain_and_point_to_accounts():
    from dropdeck import discover

    out = discover.refresh()
    assert "[red]" not in out and "[/red]" not in out, out
    assert "drops auth" not in out, out
    assert "Accounts page" in out, out


def test_auth_flow_cancel_stops_default_sign_in():
    from dropdeck import login_window

    original = login_window.open_login_window
    started = threading.Event()
    cancelled = threading.Event()

    def fake_open(platform, timeout_s=1800, cancel=None, **_kwargs):
        started.set()
        if cancel is None or not cancel.wait(2.0):
            raise AssertionError("cancel event was never passed or set")
        cancelled.set()
        raise RuntimeError("sign-in cancelled")

    login_window.open_login_window = fake_open
    try:
        flow = AuthFlow()
        flow.start(Platform.TWITCH)
        assert started.wait(2.0)
        flow.cancel()
        assert cancelled.wait(2.0)
        _wait_state(flow, "error")
    finally:
        login_window.open_login_window = original


def test_legacy_playwright_login_removed():
    for name in ("login", "login_visible", "_require_playwright"):
        assert not hasattr(auth, name), f"unused Playwright login helper still present: {name}"
    assert hasattr(auth, "_launch_browser"), "diagnostic scripts still import _launch_browser"
    assert hasattr(auth, "resolve_profile"), "diagnostic scripts still import resolve_profile"


def test_backup_actions_removed():
    store, cfg = _fixtures()
    assert "backup" not in actions.ACTIONS and "restore" not in actions.ACTIONS
    for name in ("backup", "restore"):
        try:
            actions.run_action(store, cfg, {"action": name})
        except ValueError:
            pass
        else:
            raise AssertionError(f"{name} should be rejected")
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL ACTIONS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
