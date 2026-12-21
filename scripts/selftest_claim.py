"""Offline self-test of claim consent + progress reconciliation.

Run: .venv\\Scripts\\python.exe scripts\\selftest_claim.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck import claim, progress
from dropdeck.config import Config, DEFAULT_CONFIG
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


class FakeClient:
    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.calls: list[tuple[str, str]] = []

    def claim(self, campaign_id: str, reward_id: str) -> bool:
        self.calls.append((campaign_id, reward_id))
        return self.accept


def seed(store: Store) -> None:
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="c1", name="Rustmas 2026", slug="rust",
            ends_at="2027-01-05T00:00:00Z",
            rewards=[
                Reward(reward_id="r1", name="Skin", minutes_required=60, minutes_mined=60),
                Reward(reward_id="r2", name="Hoodie", minutes_required=120, minutes_mined=30),
            ],
            channels=[Channel(platform=Platform.KICK, campaign_id="c1", login="oilrats", live=True)],
        )
    )


def main() -> int:
    tmp = Path(tempfile.mkdtemp()) / "claim.db"
    store = Store(tmp)
    seed(store)

    # policy = ask (default) -> pending, nothing sent
    data = dict(DEFAULT_CONFIG)
    cfg_ask = Config(data)
    client = FakeClient()
    results = claim.execute(store, cfg_ask, {Platform.KICK: client})
    print(f"ask policy  -> {[r['outcome'] for r in results]}  sent={client.calls}")
    assert results and results[0]["outcome"] == "pending" and not client.calls

    # approving the ask sends exactly one claim
    results = claim.execute(store, cfg_ask, {Platform.KICK: client}, approve_ask=True)
    print(f"--yes       -> {[r['outcome'] for r in results]}  sent={client.calls}")
    assert results[0]["outcome"] == "claimed" and client.calls == [("c1", "r1")]

    # the reward is now claimed, so nothing is pending
    assert not claim.pending_actions(store, cfg_ask)
    row = store.conn.execute("SELECT claimed_at FROM rewards WHERE reward_id='r1'").fetchone()
    print(f"r1 claimed_at={row['claimed_at'] is not None}")
    assert row["claimed_at"] is not None

    # policy never -> skipped even when approved
    data_never = dict(DEFAULT_CONFIG)
    data_never["policies"] = {"default": {"mode": "auto", "claims": "never", "channel": {"mode": "auto", "pin": None}}}
    cfg_never = Config(data_never)
    store.conn.execute("UPDATE rewards SET claimed_at=NULL WHERE reward_id='r1'")
    store.conn.commit()
    results = claim.execute(store, cfg_never, {Platform.KICK: FakeClient()}, approve_ask=True)
    print(f"never policy -> {[r['outcome'] for r in results]}")
    assert results[0]["outcome"] == "skipped"

    # a refusing platform must not mark anything claimed
    store.conn.execute("UPDATE rewards SET claimed_at=NULL WHERE reward_id='r1'")
    store.conn.commit()
    results = claim.execute(store, cfg_ask, {Platform.KICK: FakeClient(accept=False)}, approve_ask=True)
    print(f"refusal      -> {[r['outcome'] for r in results]}")
    assert results[0]["outcome"] == "failed"
    assert not store.conn.execute("SELECT claimed_at FROM rewards WHERE reward_id='r1'").fetchone()["claimed_at"]

    # progress reconciliation
    fake_kick = type("K", (), {"progress": lambda self=None: {"data": [{"id": "r2", "units": 95}]}})()
    summary = progress.verify(store, kick=fake_kick)
    row = store.conn.execute("SELECT minutes_mined FROM rewards WHERE reward_id='r2'").fetchone()
    print(f"progress sync -> {summary}  r2 minutes={row['minutes_mined']}")
    assert row["minutes_mined"] == 95

    store.close()
    print("\nALL CLAIM/PROGRESS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
