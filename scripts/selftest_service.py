"""Offline self-test: the single-threaded service that owns the DB, miner and command queue.

Run: .venv\\Scripts\\python.exe scripts\\selftest_service.py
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

from dropdeck import auth
from dropdeck.config import Config
from dropdeck.miner import Miner, State
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.service import Service
from dropdeck.store import Store


class FakeEngine:
    name = "fake"

    def start(self, platform, login):
        return None

    def stop(self):
        return None

    def healthy(self):
        return True


def _fixtures(now=None):
    session = auth.session_path(Platform.KICK)
    session.parent.mkdir(parents=True, exist_ok=True)
    session.write_text("{}", encoding="utf-8")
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
    cfg.data["watchlist"] = ["Rustmas 2026"]
    miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine())
    return store, cfg, miner


def _service(**kwargs):
    store, cfg, miner = _fixtures()
    defaults = dict(tick_s=3600, refresh_s=3600, clock=lambda: 1000.0)
    defaults.update(kwargs)
    return Service(store, cfg, miner, **defaults), store


def test_tick_answers_a_submitted_action():
    svc, store = _service()
    result: dict = {}
    thread = threading.Thread(
        target=lambda: result.update(
            r=svc.submit_action({"action": "watch", "name": "Sunset Drop"}, timeout=5)
        )
    )
    thread.start()
    time.sleep(0.05)
    svc.tick()
    thread.join(5)
    status, text = result["r"]
    assert status == 200, (status, text)
    assert "Sunset Drop" in text, text
    assert "Sunset Drop" in svc.snapshot()["watchlist"]
    store.close()


def test_auto_claim_runs_after_refresh():
    store, cfg, miner = _fixtures()
    calls = {"refresh": 0, "claim": 0}
    svc = Service(store, cfg, miner, refresh=lambda: calls.__setitem__("refresh", calls["refresh"] + 1),
                  claim=lambda: calls.__setitem__("claim", calls["claim"] + 1),
                  tick_s=3600, refresh_s=3600, clock=lambda: 1000.0)
    svc.step()
    assert calls == {"refresh": 1, "claim": 1}, calls
    store.close()


def test_unwatch_stops_watching_on_the_next_step_not_next_tick():
    """Actions must re-tick the miner in the same step: waiting for health_tick_s (20s)
    makes unwatch/disable look like the watch keeps running."""
    svc, store = _service(tick_s=3600)
    svc.step()
    miner = svc.miners[Platform.KICK]
    assert miner.status.state is State.WATCHING, miner.status
    result: dict = {}
    thread = threading.Thread(
        target=lambda: result.update(
            r=svc.submit_action({"action": "unwatch", "platform": "kick",
                                 "name": "Rustmas 2026"}, timeout=5)
        )
    )
    thread.start()
    time.sleep(0.05)
    svc.step()
    thread.join(5)
    assert result["r"][0] == 200, result
    assert miner.status.state is State.IDLE, "unwatch must stop the watch immediately"
    store.close()


def test_tick_updates_the_snapshot():
    svc, store = _service()
    svc.tick()
    snap = svc.snapshot()
    assert snap["engine"] == "auto"
    assert "campaigns" in snap
    store.close()


def test_submit_times_out_with_503_when_nothing_ticks():
    svc, store = _service()
    status, text = svc.submit_action({"action": "refresh"}, timeout=0.1)
    assert status == 503, status
    assert "busy" in text.lower(), text
    store.close()


def test_tick_runs_the_scheduled_refresh():
    now = [1000.0]
    calls = []
    svc, store = _service(refresh=lambda: calls.append(1), refresh_s=10, clock=lambda: now[0])
    svc.tick()                      # first tick refreshes immediately
    assert len(calls) == 1, calls
    now[0] += 5                     # not due yet
    svc.tick()
    assert len(calls) == 1, calls
    now[0] += 6                     # 11s since the last refresh
    svc.tick()
    assert len(calls) == 2, calls
    store.close()


def test_tick_survives_a_miner_exception():
    class BoomEngine:
        name = "boom"

        def start(self, *args):
            raise RuntimeError("no browser")

        def stop(self):
            pass

        def healthy(self):
            return False

    store, cfg, _miner = _fixtures()
    miner = Miner(store, cfg, engine_factory=lambda mode: BoomEngine())
    svc = Service(store, cfg, miner, tick_s=3600, refresh_s=3600)
    svc.tick()
    assert svc.snapshot()["miners"]["kick"]["state"] == "Idle"
    store.close()


def test_failed_refresh_is_recorded_not_raised():
    def boom():
        raise RuntimeError("network down")

    svc, store = _service(refresh=boom, refresh_s=1, clock=lambda: 1e9)
    svc.tick()
    assert "network down" in svc.last_error, svc.last_error
    assert svc.snapshot()["engine"] == "auto"   # snapshot still served
    store.close()


def test_running_flag_starts_false_and_stop_sets_it():
    svc, store = _service()
    assert svc.running is False
    svc.stop()
    assert svc.running is False
    store.close()


def test_stop_cancels_an_active_sign_in_window():
    svc, store = _service()
    calls = []
    svc.auth.cancel = lambda: calls.append(1)
    svc.stop()
    assert calls == [1], calls
    store.close()


def test_step_ticks_the_clock_without_ticking_the_miner():
    now = [1000.0]
    store, cfg, _miner = _fixtures()
    miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine(), clock=lambda: now[0])
    svc = Service(store, cfg, miner, tick_s=3600, refresh_s=3600, clock=lambda: now[0])
    svc.step()                       # first step: miner tick starts watching
    assert svc.snapshot()["miners"]["kick"]["state"] == "Watching"
    now[0] += 4
    svc.step()                       # cheap step: snapshot only
    assert svc.snapshot()["miners"]["kick"]["elapsed_seconds"] == 4
    assert svc.snapshot()["miners"]["kick"]["total_text"].count(":") == 1
    store.close()


def test_step_uses_config_intervals_when_not_fixed():
    store, cfg, _miner = _fixtures()
    cfg.data["miner"]["health_tick_s"] = 5
    cfg.data["miner"]["progress_verify_s"] = 30
    svc = Service(store, cfg, Miner(store, cfg, engine_factory=lambda mode: FakeEngine()),
                  clock=lambda: 1000.0)
    assert svc._tick_interval() == 5
    assert svc._refresh_interval() == 30
    cfg.data["miner"]["health_tick_s"] = 12
    assert svc._tick_interval() == 12, "settings change applies without restart"
    store.close()


def test_a_saved_sign_in_forces_a_refresh():
    calls = []
    svc, store = _service(refresh=lambda: calls.append(1), refresh_s=3600)
    svc.tick()
    assert len(calls) == 1
    svc.auth._saved = "twitch"        # pretend the login thread saved a session
    svc.step()
    assert len(calls) == 2, "a saved sign-in must trigger a refresh on the service thread"
    store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL SERVICE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
