"""Offline self-test: seed a synthetic campaign and prove the ranking/cooldown logic.

Run: .venv\\Scripts\\python.exe scripts\\selftest_select.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.config import Policy
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck import select
from dropdeck.store import Store


def main() -> int:
    tmp = Path(tempfile.mkdtemp()) / "test.db"
    store = Store(tmp)

    campaign = Campaign(
        platform=Platform.KICK,
        campaign_id="camp-1",
        name="Rustmas 2026",
        slug="rust",
        ends_at="2027-01-05T00:00:00Z",
        rewards=[Reward(reward_id="r1", name="Skin", minutes_required=120, minutes_mined=40)],
        channels=[
            Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats", live=True, viewers=2400),
            Channel(platform=Platform.KICK, campaign_id="camp-1", login="moamen99", live=True, viewers=180),
            Channel(platform=Platform.KICK, campaign_id="camp-1", login="offlineguy", live=False, viewers=0),
            Channel(platform=Platform.KICK, campaign_id="camp-1", login="wrongcat", live=True, viewers=900,
                    eligible=False, reject_reason="category is valorant, campaign wants rust"),
        ],
    )
    store.upsert_campaign(campaign)
    loaded = store.campaign(Platform.KICK, "camp-1")

    policy = Policy(mode="auto", claims="ask")
    accepted, rejected = select.rank(loaded, store, policy)
    print("=== initial ranking ===")
    for verdict in accepted:
        print(f"  {verdict.channel.login:<12} score={verdict.score:6.1f}  {', '.join(verdict.reasons)}")
    for verdict in rejected:
        print(f"  REJECTED {verdict.channel.login:<12} {verdict.reasons[-1]}")

    chosen, _, _ = select.choose(loaded, store, policy)
    print(f"\nchosen: {chosen.login if chosen else None}")
    assert chosen and chosen.login == "oilrats", "highest-score live channel should win"

    # offline streamers are filtered out, never rerouted through
    assert not any(v.channel.login == "offlineguy" for v in accepted), \
        "an offline channel must never be a candidate"
    offline = next(v for v in rejected if v.channel.login == "offlineguy")
    print(f"offline rejection reason: {offline.reasons[-1]}")
    assert "not live" in offline.reasons[-1], offline.reasons

    # offline the leader -> it must be demoted into a cooldown and the next one picked
    minutes = select.penalize(store, Platform.KICK, "oilrats", "streamer went offline")
    print(f"\npenalised oilrats for {minutes} min")
    chosen, _, _ = select.choose(loaded, store, policy)
    print(f"chosen after cooldown: {chosen.login if chosen else None}")
    assert chosen and chosen.login == "moamen99", "cooldown must push selection to the next candidate"

    # a pin must override score
    pinned, _, _ = select.choose(loaded, store, Policy(channel_mode="pin", pin="moamen99"))
    print(f"chosen with pin: {pinned.login if pinned else None}")
    assert pinned and pinned.login == "moamen99"

    # escalating ladder
    ladder = [select.cooldown_minutes(i) for i in (1, 2, 3, 4, 5, 9)]
    print(f"cooldown ladder: {ladder}")
    assert ladder == sorted(ladder) and ladder[-1] == 180

    store.close()
    print("\nALL SELECTION TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
