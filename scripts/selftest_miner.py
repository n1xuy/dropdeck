"""Offline self-test of the miner state machine: selection, offline switching, cooldowns.

Run: .venv\\Scripts\\python.exe scripts\\selftest_miner.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.config import Config, DEFAULT_CONFIG
from dropdeck.miner import Miner, State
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

    def is_live(self, platform: Platform, login: str) -> bool | None:
        return login not in self.offline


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


def main() -> int:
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

    miner = Miner(store, cfg, checker=checker, engine_factory=factory)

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

    # 4. engine dies -> penalised and stopped
    engines[-1].alive = False
    status = miner.tick()
    print(f"tick4 state={status.state.value} (engine died)")
    assert status.state is State.IDLE
    until = store.cooldown_until(Platform.KICK, "beta")
    print(f"       beta cooldown until {until:%H:%M}")
    assert until is not None

    # 5. only gamma (not live) is left: it may still be chosen but scores below live ones
    status = miner.tick()
    print(f"tick5 state={status.state.value} channel={status.channel}")
    assert status.state is State.WATCHING

    sessions = store.conn.execute("SELECT channel, engine, end_reason FROM sessions ORDER BY id").fetchall()
    print("\nsessions recorded:")
    for row in sessions:
        print(f"  {row['channel']:<8} engine={row['engine']:<8} end={row['end_reason']}")
    assert len(sessions) >= 3

    kinds = [r["kind"] for r in store.decisions(30)]
    print(f"\ndecision kinds: {sorted(set(kinds))}")
    assert {"select", "watch_start", "channel_offline", "engine_unhealthy", "watch_stop"} <= set(kinds)

    store.close()
    print("\nALL MINER TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
