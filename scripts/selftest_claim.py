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

    # policy = ask -> pending, nothing sent
    data = dict(DEFAULT_CONFIG)
    data["policies"] = {"default": {"mode": "auto", "claims": "ask",
                                    "channel": {"mode": "auto", "pin": None}}}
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

    # auto policy: claimed without approval, and ask/never skipped by only_modes
    store.conn.execute("UPDATE rewards SET claimed_at=NULL WHERE reward_id='r1'")
    store.conn.commit()
    cfg_auto = Config(dict(DEFAULT_CONFIG, policies={
        "default": {"mode": "auto", "claims": "auto", "channel": {"mode": "auto", "pin": None}}}))
    auto_client = FakeClient()
    results = claim.execute(store, cfg_auto, {Platform.KICK: auto_client}, only_modes=("auto",))
    print(f"auto policy -> {[r['outcome'] for r in results]}  sent={auto_client.calls}")
    assert results[0]["outcome"] == "claimed" and auto_client.calls == [("c1", "r1")]

    # the default policy now auto-claims (user expectation: claim ready rewards itself)
    assert DEFAULT_CONFIG["policies"]["default"]["claims"] == "auto", DEFAULT_CONFIG["policies"]

    # failed claims are recorded with the reward id and not retried during cooldown
    store.conn.execute("UPDATE rewards SET claimed_at=NULL WHERE reward_id='r1'")
    store.conn.commit()
    results = claim.execute(store, cfg_auto, {Platform.KICK: FakeClient(accept=False)},
                            only_modes=("auto",))
    assert results[0]["outcome"] == "failed"
    row = store.conn.execute(
        "SELECT detail FROM decisions WHERE kind='claim_failed' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert "r1" in str(row["detail"]), row["detail"]
    retry_client = FakeClient()
    results = claim.execute(store, cfg_auto, {Platform.KICK: retry_client},
                            only_modes=("auto",), retry_cooldown_s=900)
    print("cooldown retry ->", results)
    assert results == [] and not retry_client.calls, "failed claim retried during cooldown"
    results = claim.execute(store, cfg_auto, {Platform.KICK: retry_client},
                            only_modes=("auto",), approve_ask=True)
    assert results and retry_client.calls, "manual approve must still retry"

    # Twitch claims succeed on ELIGIBLE_FOR_ALL / DROP_INSTANCE_ALREADY_CLAIMED
    from dropdeck.clients.twitch import TwitchClient
    for status in ("ELIGIBLE_FOR_ALL", "DROP_INSTANCE_ALREADY_CLAIMED"):
        client = TwitchClient.__new__(TwitchClient)
        client.user_id = "123"
        client.gql = lambda payload, st=status: [
            {"data": {"claimDropRewards": {"status": st}}}]
        assert client.claim("cid", "rid") is True, status
    client = TwitchClient.__new__(TwitchClient)
    client.user_id = "123"
    client.gql = lambda payload: [{"data": {"claimDropRewards": {"status": "LOCKED"}}}]
    assert client.claim("cid", "rid") is False
    print("twitch claim statuses ok")

    # progress reconciliation
    fake_kick = type("K", (), {"progress": lambda self=None: {"data": [{"id": "r2", "units": 95}]}})()
    summary = progress.verify(store, kick=fake_kick)
    row = store.conn.execute("SELECT minutes_mined FROM rewards WHERE reward_id='r2'").fetchone()
    print(f"progress sync -> {summary}  r2 minutes={row['minutes_mined']}")
    assert row["minutes_mined"] == 95

    # connect-required campaign: auto-claim must not call the platform, record once
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK, campaign_id="c2", name="ROTK X KICK December",
            slug="rotk", connect_url="https://rotk.app/connections/kick",
            app_connected=False,
            rewards=[Reward(reward_id="r3", name="Kick Parachute",
                            minutes_required=60, minutes_mined=60)],
            channels=[],
        )
    )
    conn_client = FakeClient()
    results = claim.execute(store, cfg_auto, {Platform.KICK: conn_client},
                            only_campaign="ROTK", only_modes=("auto",))
    print("connect required ->", results)
    assert results and results[0]["outcome"] == "blocked" and not conn_client.calls
    claim.execute(store, cfg_auto, {Platform.KICK: conn_client},
                  only_campaign="ROTK", only_modes=("auto",))
    n = store.conn.execute(
        "SELECT COUNT(*) FROM decisions WHERE kind='claim_blocked'").fetchone()[0]
    assert n == 1, n

    store.close()
    print("\nALL CLAIM/PROGRESS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
