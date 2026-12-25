"""Offline self-test: connected-game auto-run modes and connected-first ordering.

Run: .venv\\Scripts\\python.exe scripts\\selftest_auto_watch.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import actions, auth, guard, state
from dropdeck.config import Config
from dropdeck.discover import _kick_connected_map
from dropdeck.miner import Miner
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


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


def _fixtures():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    cfg = Config.load()
    cfg.data["watchlist"] = []
    cfg.data["excluded"] = []
    cfg.data["watch_mode"] = "manual"
    cfg.save()
    for platform in (Platform.TWITCH, Platform.KICK):
        path = auth.session_path(platform)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    specs = [
        ("tw-connected", Platform.TWITCH, "Connected Early", True, "2027-01-01T00:00:00Z", 50,
         "https://twitch.example/link"),
        ("tw-unconnected", Platform.TWITCH, "Unconnected Soon", False, "2026-12-26T00:00:00Z", 10,
         "https://twitch.example/link2"),
        ("ki-connected", Platform.KICK, "Rustmas 2026", True, "2027-02-01T00:00:00Z", 90,
         "https://kick.facepunch.com"),
        ("ki-unknown", Platform.KICK, "No Link Needed", None, "2026-12-30T00:00:00Z", 20, None),
    ]
    for cid, platform, name, connected, ends, minutes, url in specs:
        store.upsert_campaign(Campaign(
            platform=platform, campaign_id=cid, name=name, slug=cid,
            ends_at=ends, app_connected=connected, connect_url=url,
            rewards=[Reward(reward_id=cid + "-r", name="Reward",
                            minutes_required=100, minutes_mined=minutes)],
            channels=[Channel(platform=platform, campaign_id=cid, login=cid, live=True)],
        ))
    return store, cfg


def test_watch_modes_and_exclusions():
    store, cfg = _fixtures()
    assert cfg.watch_mode == "manual"
    assert [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()] == []

    actions.apply_settings(cfg, {"watch_mode": "connected"})
    assert cfg.watch_mode == "connected"
    got = {c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()}
    assert got == {"tw-connected", "ki-connected"}, got
    assert cfg.is_watched("Rustmas 2026", "ki-connected", "kick", True) is True
    assert cfg.is_watched("Unconnected Soon", "tw-unconnected", "twitch", False) is False

    # A legacy fixed watchlist entry can be removed without excluding the campaign:
    # automatic modes keep checking it like any other connected drop.
    cfg.data["watchlist"] = ["kick:Rustmas 2026"]
    cfg.save()
    out = actions.run_action(store, cfg, {"action": "unpin", "name": "Rustmas 2026",
                                          "platform": "kick"})
    assert "watchlist" in out, out
    assert cfg.watchlist == [] and cfg.excluded == [], (cfg.watchlist, cfg.excluded)
    assert cfg.is_watched("Rustmas 2026", "ki-connected", "kick", True) is True
    assert "ki-connected" in {c.campaign_id for c in
                              Miner(store, cfg, engine_factory=FakeEngine).candidates()}

    actions.apply_settings(cfg, {"watch_mode": "all"})
    got = {c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()}
    assert got == {"tw-connected", "tw-unconnected", "ki-connected", "ki-unknown"}, got

    # Explicit exclusion wins in every automatic mode.
    actions.run_action(store, cfg, {"action": "unwatch", "name": "Rustmas 2026",
                                    "platform": "kick"})
    assert "kick:Rustmas 2026" in cfg.excluded
    assert cfg.is_watched("Rustmas 2026", "ki-connected", "kick", True) is False
    assert "ki-connected" not in {c.campaign_id for c in
                                  Miner(store, cfg, engine_factory=FakeEngine).candidates()}

    actions.run_action(store, cfg, {"action": "watch", "name": "Rustmas 2026",
                                    "platform": "kick"})
    assert cfg.excluded == []
    assert cfg.is_watched("Rustmas 2026", "ki-connected", "kick", True) is True

    try:
        actions.apply_settings(cfg, {"watch_mode": "invalid"})
        raise AssertionError("invalid watch_mode should be rejected")
    except ValueError:
        pass
    store.close()
    print("  ok  test_watch_modes_and_exclusions")


def test_connected_first_priority_order():
    store, cfg = _fixtures()
    actions.apply_settings(cfg, {"watch_mode": "all"})
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    # Connected campaigns first (earliest end first), then non-connected (earliest end first).
    assert ids == ["tw-connected", "ki-connected", "tw-unconnected", "ki-unknown"], ids

    # Manual picks come right after connected campaigns in the same tier.
    cfg.data["watchlist"] = ["kick:No Link Needed"]
    cfg.save()
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    assert ids == ["tw-connected", "ki-connected", "ki-unknown", "tw-unconnected"], ids

    snap = state.snapshot(store, cfg, Miner(store, cfg, engine_factory=FakeEngine))
    assert snap["watch_mode"] == "all"
    assert snap["excluded"] == []
    rust = next(c for c in snap["campaigns"] if c["name"] == "Rustmas 2026")
    assert rust["connected"] is True and rust["connect_url"] == "https://kick.facepunch.com"
    assert rust["watched"] is True
    assert snap["diagnostics"]["checks"][0]["code"] == "auth"
    store.close()
    print("  ok  test_connected_first_priority_order")


def test_guard_all_done_with_auto_mode():
    store, cfg = _fixtures()
    actions.apply_settings(cfg, {"watch_mode": "connected"})
    cfg.data["guard"]["stop_when_all_claimed"] = True
    cfg.save()
    assert guard.all_watched_done(store, cfg) is False
    for campaign in store.campaigns():
        for reward in campaign.rewards:
            reward.minutes_mined = reward.minutes_required
            reward.claimed_at = "server"
        store.upsert_campaign(campaign)
    assert guard.all_watched_done(store, cfg) is True
    store.close()
    print("  ok  test_guard_all_done_with_auto_mode")


def test_kick_connected_map_and_store_migration():
    payload = {"data": [
        {"id": 11, "user_app_connected": True},
        {"id": 12, "user_app_connected": False},
        {"id": 13},
    ]}
    assert _kick_connected_map(payload) == {"11": True, "12": False}
    assert _kick_connected_map({"data": None}) == {}

    # Simulate an old database (no app_connected / connect_url columns).
    legacy = Path(tempfile.mkdtemp()) / "legacy.db"
    conn = sqlite3.connect(str(legacy))
    conn.executescript("""
        CREATE TABLE campaigns (
            platform TEXT NOT NULL, campaign_id TEXT NOT NULL, name TEXT NOT NULL,
            game_name TEXT, game_id TEXT, slug TEXT, starts_at TEXT, ends_at TEXT,
            status TEXT NOT NULL DEFAULT 'active', updated_at TEXT NOT NULL,
            PRIMARY KEY (platform, campaign_id)
        );
        INSERT INTO campaigns(platform, campaign_id, name, updated_at)
        VALUES('kick', 'old-1', 'Legacy Drop', '2026-01-01T00:00:00Z');
    """)
    conn.commit()
    conn.close()

    store = Store(legacy)
    rows = store.campaigns()
    assert len(rows) == 1 and rows[0].name == "Legacy Drop"
    assert rows[0].app_connected is True and rows[0].connect_url is None
    updated = Campaign(platform=Platform.KICK, campaign_id="old-1", name="Legacy Drop",
                       app_connected=False, connect_url="https://kick.facepunch.com")
    store.upsert_campaign(updated)
    assert store.campaigns()[0].app_connected is False
    # A later refresh without a connect URL keeps the previously known link.
    store.upsert_campaign(Campaign(platform=Platform.KICK, campaign_id="old-1", name="Legacy Drop"))
    assert store.campaigns()[0].connect_url == "https://kick.facepunch.com"
    store.close()
    print("  ok  test_kick_connected_map_and_store_migration")


def test_reopen_migrates_restored_old_database():
    """Restoring a backup from before app_connected existed must not crash reopen()."""
    tmp = Path(tempfile.mkdtemp())
    store = Store(tmp / "t.db")
    store.close()

    old = tmp / "old.db"
    conn = sqlite3.connect(str(old))
    conn.executescript("""
        CREATE TABLE campaigns (
            platform TEXT NOT NULL, campaign_id TEXT NOT NULL, name TEXT NOT NULL,
            game_name TEXT, game_id TEXT, slug TEXT, starts_at TEXT, ends_at TEXT,
            status TEXT NOT NULL DEFAULT 'active', updated_at TEXT NOT NULL,
            connect_url TEXT,
            PRIMARY KEY (platform, campaign_id)
        );
        INSERT INTO campaigns(platform, campaign_id, name, updated_at, connect_url)
        VALUES('kick', 'old-1', 'Old Backup Drop', '2026-01-01T00:00:00Z', 'https://kick.facepunch.com');
    """)
    conn.commit()
    conn.close()

    store = Store(tmp / "t.db")
    store.path = old
    store.reopen()
    rows = store.campaigns()
    assert len(rows) == 1 and rows[0].name == "Old Backup Drop"
    assert rows[0].app_connected is True
    assert rows[0].connect_url == "https://kick.facepunch.com"
    store.close()
    print("  ok  test_reopen_migrates_restored_old_database")


def test_game_priority_order_and_actions():
    store, cfg = _fixtures()
    actions.apply_settings(cfg, {"watch_mode": "connected"})
    # Default connected order: earliest end first.
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    assert ids == ["tw-connected", "ki-connected"], ids

    # User picks "Rustmas 2026" first, then "Connected Early" (by game or campaign name).
    actions.run_action(store, cfg, {"action": "priority", "op": "add", "name": "Rustmas 2026"})
    actions.run_action(store, cfg, {"action": "priority", "op": "add", "name": "Connected Early"})
    assert cfg.game_priority == ["Connected Early", "Rustmas 2026"], cfg.game_priority
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    assert ids == ["tw-connected", "ki-connected"], ids

    # Promoting Rustmas to the top changes which connected campaign runs first.
    actions.run_action(store, cfg, {"action": "priority", "op": "add", "name": "Rustmas 2026"})
    assert cfg.game_priority == ["Rustmas 2026", "Connected Early"]
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    assert ids == ["ki-connected", "tw-connected"], ids

    actions.run_action(store, cfg, {"action": "priority", "op": "down", "name": "Rustmas 2026"})
    assert cfg.game_priority == ["Connected Early", "Rustmas 2026"]
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    assert ids == ["tw-connected", "ki-connected"], ids

    actions.run_action(store, cfg, {"action": "priority", "op": "up", "name": "Rustmas 2026"})
    assert cfg.game_priority == ["Rustmas 2026", "Connected Early"]
    actions.run_action(store, cfg, {"action": "priority", "op": "remove", "name": "Rustmas 2026"})
    assert cfg.game_priority == ["Connected Early"]

    # Exclusion still wins over priority.
    actions.run_action(store, cfg, {"action": "unwatch", "name": "Connected Early",
                                    "platform": "twitch"})
    ids = [c.campaign_id for c in Miner(store, cfg, engine_factory=FakeEngine).candidates()]
    assert ids == ["ki-connected"], ids

    # Settings can also replace the whole priority list.
    actions.apply_settings(cfg, {"game_priority": ["Rustmas 2026", "twitch:Connected Early"]})
    assert cfg.game_priority == ["Rustmas 2026", "twitch:Connected Early"]
    snap = state.snapshot(store, cfg, Miner(store, cfg, engine_factory=FakeEngine))
    assert snap["game_priority"] == ["Rustmas 2026", "twitch:Connected Early"]
    store.close()
    print("  ok  test_game_priority_order_and_actions")


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ALL AUTO-WATCH TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
