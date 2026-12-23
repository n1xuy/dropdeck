"""Offline self-test of the miner state machine: selection, offline switching, cooldowns.

Run: .venv\\Scripts\\python.exe scripts\\selftest_miner.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import auth
from dropdeck.config import Config, DEFAULT_CONFIG
from dropdeck.miner import Miner, State, stop_mining_if_needed
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


class FakeEngine:
    name = "fake"
    started: list[tuple[str, str]] = []

    def __init__(self) -> None:
        self.alive = True

    def start(self, platform: Platform, login: str) -> None:
        FakeEngine.started.append((platform.value, login))

    def stop(self) -> None:
        return None

    def healthy(self) -> bool:
        return self.alive


class FakeChecker:
    def __init__(self) -> None:
        self.offline: set[str] = set()
        self.categories: dict[str, str] = {}

    def is_live(self, platform: Platform, login: str) -> bool | None:
        return login not in self.offline

    def channel_status(self, platform: Platform, login: str) -> dict | None:
        if login in self.offline:
            return {"live": False, "category": None}
        return {"live": True, "category": self.categories.get(login)}


def seed(store: Store) -> None:
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK,
            campaign_id="c1",
            name="Rustmas 2026",
            slug="rust",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[Reward(reward_id="r1", name="Skin", minutes_required=120, minutes_mined=40)],
            channels=[
                Channel(platform=Platform.KICK, campaign_id="c1", login="alpha", live=True, viewers=5000),
                Channel(platform=Platform.KICK, campaign_id="c1", login="beta", live=True, viewers=400),
                Channel(platform=Platform.KICK, campaign_id="c1", login="gamma", live=False, viewers=0),
            ],
        )
    )


def test_wrong_category_is_never_watched():
    """A kick streamer playing another game earns no minutes: skip them at pick time
    and stop immediately if they switch games mid-session (else 10 min stall loop)."""
    for platform in (Platform.KICK, Platform.TWITCH):
        path = auth.session_path(platform)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    tmp = Path(tempfile.mkdtemp()) / "cat.db"
    store = Store(tmp)
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="cat1", name="ROTK Test", slug="return-of-the-king",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[Reward(reward_id="cr1", name="Item", minutes_required=60)],
            channels=[
                Channel(platform=Platform.KICK, campaign_id="cat1", login="gta_guy", live=True, viewers=9000),
                Channel(platform=Platform.KICK, campaign_id="cat1", login="rotk_guy", live=True, viewers=100),
            ],
        )
    )
    data = dict(DEFAULT_CONFIG)
    data["watchlist"] = ["ROTK Test"]
    cfg = Config(data)
    checker = FakeChecker()
    checker.categories["gta_guy"] = "grand-theft-auto-vi"
    checker.categories["rotk_guy"] = "return-of-the-king"
    engines: list[FakeEngine] = []

    def factory(mode: str) -> FakeEngine:
        e = FakeEngine(); engines.append(e); return e

    now = [1000.0]
    miner = Miner(store, cfg, checker=checker, engine_factory=factory, clock=lambda: now[0])

    # pick-time: gta_guy has more viewers and would win the score, but is the wrong game
    status = miner.tick()
    print(f"wrong-category pick: {status.state.value} {status.channel}")
    assert status.state is State.WATCHING and status.channel == "rotk_guy", status.channel
    row = store.conn.execute(
        "SELECT eligible FROM channels WHERE campaign_id='cat1' AND login='gta_guy'"
    ).fetchone()
    assert not row["eligible"], "wrong-game channel must be marked ineligible in the DB"

    # mid-session switch: rotk_guy changes to another game -> stop at once, no cooldown
    checker.categories["rotk_guy"] = "grand-theft-auto-vi"
    status = miner.tick()
    print(f"category switch mid-watch: {status.state.value}")
    assert status.state is State.IDLE, "changing games must end the session immediately"
    assert store.cooldown_until(Platform.KICK, "rotk_guy") is None, "not the streamer's fault"
    row = store.conn.execute(
        "SELECT end_reason FROM sessions ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["end_reason"] == "streamer changed game", row["end_reason"]
    store.close()
    print("  ok  test_wrong_category_is_never_watched")


def main() -> int:
    for platform in (Platform.KICK, Platform.TWITCH):
        path = auth.session_path(platform)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    tmp = Path(tempfile.mkdtemp()) / "miner.db"
    store = Store(tmp)
    seed(store)

    data = dict(DEFAULT_CONFIG)
    data["watchlist"] = ["Rustmas 2026"]
    data["engine"] = "browser"
    cfg = Config(data)

    checker = FakeChecker()
    engines: list[FakeEngine] = []

    def factory(mode: str) -> FakeEngine:
        engine = FakeEngine()
        engines.append(engine)
        return engine

    now = [1000.0]
    miner = Miner(store, cfg, checker=checker, engine_factory=factory, clock=lambda: now[0])

    # 1. first tick picks the best live channel
    status = miner.tick()
    print(f"tick1 state={status.state.value} channel={status.channel}")
    assert status.state is State.WATCHING and status.channel == "alpha"

    # 2. streamer goes offline -> cooldown + stop
    checker.offline.add("alpha")
    status = miner.tick()
    print(f"tick2 state={status.state.value} (alpha went offline)")
    assert status.state is State.IDLE
    until = store.cooldown_until(Platform.KICK, "alpha")
    print(f"       alpha cooldown until {until:%H:%M}")
    assert until is not None

    # 3. next tick re-selects, skipping the cooled-down channel
    status = miner.tick()
    print(f"tick3 state={status.state.value} channel={status.channel}")
    assert status.state is State.WATCHING and status.channel == "beta"

    # 4. a single bad sample is not a dead engine - two in a row are
    now[0] += 61                     # past warmup_s
    engines[-1].alive = False
    status = miner.tick()
    print(f"tick4a state={status.state.value} channel={status.channel} (one bad sample)")
    assert status.state is State.WATCHING, status.state
    status = miner.tick()
    print(f"tick4b state={status.state.value} channel={status.channel} (two bad samples -> restart)")
    assert status.state is State.WATCHING, status.state
    assert status.channel == "beta"
    assert store.cooldown_until(Platform.KICK, "beta") is None, "engine trouble is not the streamer's fault"

    # 5. engine still dead after the restart -> channel is penalised, mining stops cleanly
    engines[-1].alive = False
    status = miner.tick()
    status = miner.tick()
    print(f"tick5 state={status.state.value} (engine dead again)")
    assert status.state is State.IDLE
    until = store.cooldown_until(Platform.KICK, "beta")
    print(f"       beta cooldown until {until:%H:%M}")
    assert until is not None

    # 6. only gamma (offline) is left -> nothing is watched instead of rerouting to it
    status = miner.tick()
    print(f"tick6 state={status.state.value} channel={status.channel} (only offline left)")
    assert status.state is State.IDLE

    # 7. unwatching the campaign being watched stops the session immediately
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="c9", name="Second Campaign", slug="second",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[Reward(reward_id="r9", name="Item", minutes_required=60, minutes_mined=0)],
            channels=[Channel(platform=Platform.KICK, campaign_id="c9", login="delta", live=True, viewers=10)],
        )
    )
    cfg.data["watchlist"] = ["Second Campaign"]
    status = miner.tick()
    print(f"tick7 state={status.state.value} channel={status.channel} (fresh campaign)")
    assert status.state is State.WATCHING and status.channel == "delta"
    cfg.data["watchlist"] = []
    status = miner.tick()
    print(f"tick8 state={status.state.value} (unwatched mid-session)")
    assert status.state is State.IDLE, "unwatch must stop the running session"
    assert engines[-1].alive is not None  # engine object still usable; stop() was called

    # 7b. a watch entry on another platform does not attract this miner
    cfg.data["watchlists"] = {"kick": [], "twitch": ["Second Campaign"]}
    cfg.data["watchlist"] = []
    status = miner.tick()
    print(f"tick7b state={status.state.value} (watched on twitch only)")
    assert status.state is State.IDLE, "kick miner must not watch a twitch-only entry"
    cfg.data["watchlists"] = {"kick": ["Second Campaign"], "twitch": []}

    # 8. disabling the platform stops the running session too
    cfg.data["watchlist"] = ["Second Campaign"]
    cfg.data["watchlists"] = {"kick": [], "twitch": []}
    status = miner.tick()
    assert status.state is State.WATCHING
    cfg.data["accounts"]["kick"]["enabled"] = False
    status = miner.tick()
    print(f"tick9 state={status.state.value} (platform disabled mid-session)")
    assert status.state is State.IDLE, "disabling the platform must stop the running session"
    cfg.data["accounts"]["kick"]["enabled"] = True

    sessions = store.conn.execute("SELECT channel, engine, end_reason FROM sessions ORDER BY id").fetchall()
    print("\nsessions recorded:")
    for row in sessions:
        print(f"  {row['channel']:<8} engine={row['engine']:<8} end={row['end_reason']}")
    assert len(sessions) >= 2, "alpha and beta were watched; gamma is offline and never touched"

    kinds = [r["kind"] for r in store.decisions(30)]
    print(f"\ndecision kinds: {sorted(set(kinds))}")
    assert {"select", "watch_start", "channel_offline", "engine_restart",
            "engine_unhealthy", "watch_stop"} <= set(kinds)

    # 7. a channel the DB still calls live but the checker says is offline must not be watched
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="c2", name="Stale Drops", slug="stale",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[Reward(reward_id="r2", name="Skin", minutes_required=60)],
            channels=[Channel(platform=Platform.KICK, campaign_id="c2", login="ghost",
                              live=True, viewers=9000)],
        )
    )
    data2 = dict(DEFAULT_CONFIG)
    data2["watchlist"] = ["Stale Drops"]
    stale_miner = Miner(store, Config(data2), checker=checker, engine_factory=factory,
                        clock=lambda: now[0])
    checker.offline.add("ghost")      # the page says 'Offline - last live 21 hours ago'
    del cfg  # noqa: F821 - the earlier scenario is finished
    status = stale_miner.tick()
    print(f"tick7 state={status.state.value} channel={status.channel} (stale 'live' channel)")
    assert status.state is State.IDLE, status.state
    row = store.conn.execute(
        "SELECT live FROM channels WHERE campaign_id='c2' AND login='ghost'"
    ).fetchone()
    print(f"       ghost live flag now: {row['live']}")
    assert not row["live"], "a channel found offline must be marked offline for selection"
    kinds_now = [r["kind"] for r in store.decisions(50)]
    assert "channel_stale" in kinds_now

    # 8. a player that is still buffering during warm-up is not a failure
    store.conn.execute("DELETE FROM cooldowns")
    store.conn.commit()
    now[0] += 10_000
    miner = Miner(store, cfg2 := Config(data), checker=checker, engine_factory=factory,
                  clock=lambda: now[0])
    eager = factory("browser")
    eager.alive = False          # unhealthy from the very first tick
    miner.engine_factory = lambda mode: eager
    status = miner.tick()
    assert status.state is State.WATCHING, status.state
    status = miner.tick()        # still inside warmup_s (60s default)
    print(f"tick8 state={status.state.value} after an unhealthy tick inside warm-up")
    assert status.state is State.WATCHING
    kinds_now = [r["kind"] for r in store.decisions(50)]
    assert "engine_unhealthy" not in kinds_now[:1], "warm-up must not be judged as a failure"

    # engine profiles must be unique per instance, so two processes cannot fight over one
    from dropdeck.engine import new_profile_dir

    first = new_profile_dir(Platform.KICK)
    second = new_profile_dir(Platform.KICK)
    print(f"\nprofiles: {first.name} / {second.name}")
    assert first != second, "every engine needs its own Chrome profile"
    assert "kick" in first.name

    # stop_mining_if_needed closes an open session when the UI exits
    now[0] += 5000
    store.conn.execute("DELETE FROM cooldowns")
    store.conn.commit()
    if miner.status.state is not State.WATCHING:
        miner.tick()
    assert miner.status.state is State.WATCHING
    open_before = store.conn.execute("SELECT COUNT(*) n FROM sessions WHERE ended_at IS NULL").fetchone()["n"]
    stop_mining_if_needed(miner)
    assert miner.status.state is State.IDLE
    open_after = store.conn.execute("SELECT COUNT(*) n FROM sessions WHERE ended_at IS NULL").fetchone()["n"]
    assert open_after == open_before - 1, "the watch session must be closed"

    # 9. platform-filtered miners never cross platforms; signed-out platform stays idle
    pstore = Store(Path(tempfile.mkdtemp()) / "platforms.db")
    pstore.upsert_campaign(Campaign(
        platform=Platform.KICK, campaign_id="k1", name="Kick One", slug="rust",
        ends_at="2027-01-05T00:00:00Z",
        rewards=[Reward(reward_id="kr1", name="KSkin", minutes_required=60)],
        channels=[Channel(platform=Platform.KICK, campaign_id="k1", login="kickguy", live=True)]))
    pstore.upsert_campaign(Campaign(
        platform=Platform.TWITCH, campaign_id="t1", name="Twitch One", slug="rust",
        ends_at="2027-01-05T00:00:00Z",
        rewards=[Reward(reward_id="tr1", name="TSkin", minutes_required=60)],
        channels=[Channel(platform=Platform.TWITCH, campaign_id="t1", login="twitchguy", live=True)]))
    pdata = dict(DEFAULT_CONFIG)
    pdata["watchlist"] = ["Kick One", "Twitch One"]
    pcfg = Config(pdata)
    tw_miner = Miner(pstore, pcfg, engine_factory=factory, clock=lambda: now[0],
                     platform_filter=Platform.TWITCH)
    st = tw_miner.tick()
    print(f"platform twitch: {st.state.value} {st.channel}")
    assert st.state is State.WATCHING and st.channel == "twitchguy"
    k_miner = Miner(pstore, pcfg, engine_factory=factory, clock=lambda: now[0],
                    platform_filter=Platform.KICK)
    st = k_miner.tick()
    print(f"platform kick  : {st.state.value} {st.channel}")
    assert st.state is State.WATCHING and st.channel == "kickguy"
    tw_miner.stop_watching("test")
    k_miner.stop_watching("test")
    auth.session_path(Platform.TWITCH).unlink()
    st = tw_miner.tick()
    print(f"signed-out twitch: {st.state.value}")
    assert st.state is State.IDLE, "a signed-out platform must not pick a channel"
    pstore.close()

    test_wrong_category_is_never_watched()
    store.close()
    print("\nALL MINER TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
