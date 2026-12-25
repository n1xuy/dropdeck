"""Offline self-test: the plain-dict state snapshot every view reads.

Run: .venv\\Scripts\\python.exe scripts\\selftest_state.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# hard-set (not setdefault): this offline test must not read a polluted home config
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import auth
from dropdeck.models import Platform
from dropdeck.config import Config
from dropdeck.miner import Miner
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck import state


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
            Reward(reward_id="r1", name="Sleigh", minutes_required=60,
                   minutes_mined=60, claimed_at="server"),
            Reward(reward_id="r2", name="Gingerbread Furnace", minutes_required=180,
                   minutes_mined=90),
        ],
        channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats", live=True)],
    )
    store.upsert_campaign(campaign)
    store.upsert_account(Platform.KICK, "axiomten", "")
    store.upsert_account(Platform.TWITCH, None, "")
    auth.session_path(Platform.KICK).write_text("{}", encoding="utf-8")

    cfg = Config.load()
    cfg.data["watchlist"] = ["Rustmas 2026"]
    miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine(), clock=lambda: now[0])
    return store, cfg, miner, campaign, campaign.channels[0]


def test_live_drop_countdown():
    now = [1000.0]
    store, cfg, miner, campaign, channel = _fixtures(now)
    miner.start_watching(campaign, channel)
    snap = state.snapshot(store, cfg, miner)
    kick = next(c for c in snap["campaigns"] if c["platform"] == "kick")
    r2 = next(r for r in kick["rewards"] if r["id"] == "r2")  # 90/180 mined
    assert r2["left_seconds"] == 90 * 60
    now[0] = 1065.0
    snap2 = state.snapshot(store, cfg, miner)
    kick2 = next(c for c in snap2["campaigns"] if c["platform"] == "kick")
    r2b = next(r for r in kick2["rewards"] if r["id"] == "r2")
    assert r2b["left_seconds"] == 90 * 60 - 65
    r1 = next(r for r in kick2["rewards"] if r["id"] == "r1")
    assert r1["left_seconds"] == 0
    store.close()
    print("  ok  test_live_drop_countdown")


def test_connect_campaign_fields():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    store.upsert_campaign(Campaign(
        platform=Platform.KICK, campaign_id="rotk", name="ROTK X KICK December",
        slug="rotk", connect_url="https://rotk.app/connections/kick",
        app_connected=False,
        rewards=[Reward(reward_id="rw", name="Kick Parachute", minutes_required=60)],
        channels=[],
    ))
    snap = state.snapshot(store, cfg, miner)
    c = next(c for c in snap["campaigns"] if c["name"] == "ROTK X KICK December")
    assert c["connect_url"] == "https://rotk.app/connections/kick"
    assert c["app_connected"] is False
    store.close()
    print("  ok  test_connect_campaign_fields")


def test_snapshot_shape_and_values():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    snap = state.snapshot(store, cfg, miner)
    assert set(snap) == {"accounts", "engine", "watch_mode", "watchlist", "watchlists",
                        "excluded", "game_priority", "miners", "campaigns", "decisions",
                        "settings", "auth", "guard", "diagnostics"}
    assert "backups" not in snap
    kick = next(a for a in snap["accounts"] if a["platform"] == "kick")
    assert kick["username"] == "axiomten"
    assert kick["signed_in"] is True
    twitch = next(a for a in snap["accounts"] if a["platform"] == "twitch")
    assert twitch["signed_in"] is False
    assert snap["engine"] == "auto"
    assert snap["watchlist"] == ["Rustmas 2026"]
    store.close()


def test_watchlist_is_per_platform():
    """A watched Kick campaign must not mark the same-named Twitch campaign watched."""
    store, cfg, miner, campaign, _ch = _fixtures([1000.0])
    cfg.data["watchlist"] = []
    cfg.data["watchlists"] = {"kick": ["Rustmas 2026"], "twitch": []}
    store.upsert_campaign(
        Campaign(
            platform=Platform.TWITCH, campaign_id="tw-1", name="Rustmas 2026", slug="rust",
            ends_at="2027-01-07T19:00:00Z",
            rewards=[Reward(reward_id="twr1", name="Item", minutes_required=60)],
            channels=[],
        )
    )
    snap = state.snapshot(store, cfg, miner)
    kick = next(c for c in snap["campaigns"] if c["platform"] == "kick")
    twitch = next(c for c in snap["campaigns"] if c["platform"] == "twitch")
    assert kick["watched"] is True
    assert twitch["watched"] is False, "twitch must not inherit the kick watchlist"
    assert snap["watchlists"]["kick"] == ["Rustmas 2026"]
    assert snap["watchlists"]["twitch"] == []
    store.close()
    print("  ok  test_watchlist_is_per_platform")


def test_legacy_watchlist_migrates_to_matching_platform_only():
    store, cfg, _miner, _c, _ch = _fixtures([1000.0])
    assert cfg.watchlist == ["Rustmas 2026"]          # legacy flat list in the fixture
    cfg.migrate_watchlist(store)
    assert cfg.data["watchlist"] == []
    assert cfg.is_watched("Rustmas 2026", None, "kick") is True
    assert cfg.is_watched("Rustmas 2026", None, "twitch") is False
    store.close()
    print("  ok  test_legacy_watchlist_migrates_to_matching_platform_only")


def test_snapshot_never_contains_none_text():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    store.upsert_account(Platform.TWITCH, None, "")
    snap = state.snapshot(store, cfg, miner)
    for account in snap["accounts"]:
        assert isinstance(account["username"], str)
        assert account["username"] not in ("None", "", "?")
    for campaign in snap["campaigns"]:
        assert isinstance(campaign["rewards"], list)
    store.close()


def test_reward_rows_carry_seconds_and_claimed():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    snap = state.snapshot(store, cfg, miner)
    campaign = next(c for c in snap["campaigns"] if c["name"] == "Rustmas 2026")
    furnace = next(r for r in campaign["rewards"] if r["name"] == "Gingerbread Furnace")
    assert furnace["left_text"] == "1:30:00"
    assert furnace["claimed"] is False
    sleigh = next(r for r in campaign["rewards"] if r["name"] == "Sleigh")
    assert sleigh["claimed"] is True
    assert campaign["watched"] is True
    store.close()


def test_miner_section_reports_elapsed_seconds():
    now = [1000.0]
    store, cfg, miner, campaign, channel = _fixtures(now)
    miner.start_watching(campaign, channel)
    now[0] = 1061.0
    snap = state.snapshot(store, cfg, miner)
    assert snap["miners"]["kick"]["state"] == "Watching"
    assert snap["miners"]["kick"]["elapsed_seconds"] == 61
    assert snap["miners"]["kick"]["elapsed_text"] == "1:01"
    assert snap["miners"]["kick"]["total_text"] == "1:30:00", snap["miners"]["kick"]["total_text"]
    miner.stop_watching("test")
    store.close()


def test_miner_section_is_idle_without_a_session():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    snap = state.snapshot(store, cfg, miner)
    assert snap["miners"]["kick"]["state"] == "Idle"
    assert snap["miners"]["kick"]["elapsed_seconds"] is None
    store.close()


def test_snapshot_survives_non_ascii_names():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    store.upsert_campaign(Campaign(platform=Platform.KICK, campaign_id="camp-2",
                                   name="TFT 🎄 Édition", slug="tft"))
    snap = state.snapshot(store, cfg, miner)
    assert any(c["name"] == "TFT 🎄 Édition" for c in snap["campaigns"])
    store.close()


def test_decisions_are_newest_first():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    store.decide(Platform.KICK, "first", {})
    store.decide(Platform.KICK, "second", {})
    snap = state.snapshot(store, cfg, miner)
    kinds = [d["kind"] for d in snap["decisions"]]
    assert kinds[0] == "second" and "first" in kinds
    store.close()


def test_accounts_always_list_both_platforms():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    store.conn.execute("DELETE FROM accounts")
    store.conn.commit()
    auth.session_path(Platform.KICK).unlink(missing_ok=True)
    auth.session_path(Platform.TWITCH).unlink(missing_ok=True)
    snap = state.snapshot(store, cfg, miner)
    platforms = [a["platform"] for a in snap["accounts"]]
    assert platforms == ["twitch", "kick"], platforms
    assert all(a["signed_in"] is False for a in snap["accounts"])
    assert all(a["username"] == "not signed in" for a in snap["accounts"])
    store.close()


def test_snapshot_lists_both_platform_miners():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    twitch_miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine(),
                         platform_filter=Platform.TWITCH, clock=lambda: 1000.0)
    snap = state.snapshot(store, cfg, {Platform.KICK: miner, Platform.TWITCH: twitch_miner})
    assert set(snap["miners"]) == {"kick", "twitch"}
    assert snap["miners"]["twitch"]["platform"] == "twitch"
    assert snap["miners"]["kick"]["state"] == "Idle"
    store.close()


def test_snapshot_exposes_settings_and_auth():
    store, cfg, miner, _c, _ch = _fixtures([1000.0])
    snap = state.snapshot(store, cfg, miner, auth={"platform": "twitch", "state": "waiting",
                                                   "message": "sign in"})
    assert snap["settings"]["engine"] == "auto"
    assert snap["settings"]["miner"]["health_tick_s"] == 20
    assert snap["settings"]["accounts"] == {"twitch": True, "kick": True}
    assert snap["auth"]["state"] == "waiting"
    assert snap["auth"]["platform"] == "twitch"
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL STATE TESTS PASSED")
    return 0


def test_store_is_thread_safe():
    """Parallel discovery workers share one Store; writes from worker threads must not raise."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from dropdeck.store import Store

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "t.db")
        errors: list[BaseException] = []

        def work(i: int) -> None:
            try:
                store.audit(Platform.KICK, "GET", f"https://x/{i}", 200, 5, "")
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=work, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(work, range(8, 16)))
        store.conn.commit()
        rows = store.conn.execute("SELECT COUNT(*) FROM http_audit").fetchone()[0]
        store.close()
        assert not errors, errors
        assert rows == 12, rows
    print("  ok  test_store_is_thread_safe")


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        if not test.__name__.startswith("test_store"):
            print(f"  ok  {test.__name__}")
    print("\nALL STATE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
