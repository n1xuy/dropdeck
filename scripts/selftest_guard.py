"""Offline self-test: quiet hours, daily watch cap, auto-stop and memory guard.

Run: .venv\\Scripts\\python.exe scripts\\selftest_guard.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck.config import Config
from dropdeck.guard import Guard, in_quiet_hours, pause_reason, today_stats
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


def _fixture():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    cfg = Config.load()
    cfg.data["watchlist"] = ["Rustmas"]
    cfg.save()
    store.upsert_campaign(Campaign(
        platform=Platform.KICK, campaign_id="c1", name="Rustmas", slug="rust",
        ends_at="2027-01-07T19:00:00Z",
        rewards=[Reward(reward_id="r1", name="Sleigh", minutes_required=60, minutes_mined=10)],
        channels=[Channel(platform=Platform.KICK, campaign_id="c1", login="oilrats", live=True)],
    ))
    return store, cfg


def _at_local(hour: int, minute: int = 0) -> float:
    now = datetime.now().astimezone()
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()


def test_quiet_hours_including_midnight():
    guard = {"quiet_start": "23:00", "quiet_end": "07:00"}
    assert in_quiet_hours(guard, clock=lambda: _at_local(23, 59)) is True
    assert in_quiet_hours(guard, clock=lambda: _at_local(1, 0)) is True
    assert in_quiet_hours(guard, clock=lambda: _at_local(12, 0)) is False
    assert in_quiet_hours({"quiet_start": "", "quiet_end": ""},
                          clock=lambda: _at_local(1, 0)) is False
    # Same-day window
    assert in_quiet_hours({"quiet_start": "09:00", "quiet_end": "17:00"},
                          clock=lambda: _at_local(10, 0)) is True
    assert in_quiet_hours({"quiet_start": "09:00", "quiet_end": "17:00"},
                          clock=lambda: _at_local(18, 0)) is False
    print("  ok  test_quiet_hours_including_midnight")


def test_daily_limit_and_all_done():
    store, cfg = _fixture()
    assert pause_reason(cfg, store) is None
    # Simulate 91 minutes watched today (limit 90). Use an explicit timestamp inside
    # today's local window; SQLite's datetime('now') is UTC and can fall on "yesterday"
    # local time just after local midnight.
    now = datetime.now(timezone.utc)
    store.conn.execute(
        "INSERT INTO sessions(platform, campaign_id, channel, engine, started_at, minutes_start) "
        "VALUES('kick','c1','oilrats','fake',?,0)",
        (now.isoformat(),),
    )
    store.conn.execute(
        "UPDATE sessions SET ended_at=?, minutes_end=91 WHERE id=1",
        ((now + timedelta(minutes=91)).isoformat(),),
    )
    store.conn.commit()
    assert today_stats(store)["watched_seconds"] >= 90 * 60
    cfg.data["guard"]["daily_minutes_limit"] = 90
    assert pause_reason(cfg, store) == "daily_limit"
    cfg.data["guard"]["daily_minutes_limit"] = 0

    # All rewards claimed => stop_when_all_claimed triggers
    cfg.data["guard"]["stop_when_all_claimed"] = True
    assert pause_reason(cfg, store) is None
    store.mark_claimed(Platform.KICK, "c1", "r1")
    assert pause_reason(cfg, store) == "all_done"
    store.close()
    print("  ok  test_daily_limit_and_all_done")


def test_guard_state_and_notification_dedup():
    store, cfg = _fixture()
    guard = Guard()
    out = guard.evaluate(cfg, store, {"mib": 640, "tabs": 2})
    assert out["paused"] is False
    assert out["browser"]["mib"] == 640
    assert out["memory_reload"] is False
    cfg.data["guard"]["memory_limit_mib"] = 500
    out = guard.evaluate(cfg, store, {"mib": 640, "tabs": 2})
    assert out["memory_reload"] is True
    assert guard.should_notify("claim:r1") is True
    assert guard.should_notify("claim:r1") is False
    assert guard.should_notify("claim:r2") is True
    store.close()
    print("  ok  test_guard_state_and_notification_dedup")


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL GUARD TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
