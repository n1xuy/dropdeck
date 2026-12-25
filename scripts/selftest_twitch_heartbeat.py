"""Offline self-test of the low-memory Twitch heartbeat engine and its fallback.

Run: .venv\\Scripts\\python.exe scripts\\selftest_twitch_heartbeat.py
"""

from __future__ import annotations

import base64
import copy
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import auth
from dropdeck.config import Config, DEFAULT_CONFIG
from dropdeck.miner import Miner, State
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store
from dropdeck.twitch_heartbeat import (
    TwitchHeartbeatEngine, playlist_urls, spade_data,
)

MASTER = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=900000\nhttps://video.example/hi.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=100000\nlow.m3u8\n"
MEDIA = "#EXTM3U\n#EXTINF:2.0,\nhttps://seg.example/s1.ts\n#EXTINF:2.0,\nhttps://seg.example/s2.ts\n"


class Resp:
    def __init__(self, text: str = "", status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code


class StubHttp:
    def __init__(self, segment_status: int = 200) -> None:
        self.calls: list[tuple[str, str]] = []
        self.segment_status = segment_status

    def get(self, url, **kwargs):
        self.calls.append(("GET", url))
        if url.endswith(".m3u8?sig=sig1&token=tok1"):
            return Resp(MASTER)
        if url.endswith("low.m3u8") or "quality" in url:
            return Resp(MEDIA)
        if "www.twitch.tv/" in url:
            return Resp('<script src="https://assets.twitch.tv/config/settings.' + "a" * 32 + '.js"></script>')
        if "settings." in url:
            return Resp('{"beacon_url": "https://beacon.twitch.tv/track"}')
        raise AssertionError(f"unexpected GET {url}")

    def head(self, url, **kwargs):
        self.calls.append(("HEAD", url))
        return Resp("", self.segment_status)

    def post(self, url, **kwargs):
        self.calls.append(("POST", url))
        return Resp("", 204)

    def close(self):
        return None


class StubClient:
    def __init__(self, segment_status: int = 200) -> None:
        self._client = StubHttp(segment_status)
        self.user_id = "656787990"
        self.gql_calls: list[dict] = []
        self.broadcast = "10001"

    def stream_info(self, login):
        return {
            "id": "563445803",
            "displayName": login,
            "broadcastSettings": {"game": {"id": "491487", "displayName": "Dead by Daylight"}},
            "stream": {"id": self.broadcast},
        }

    def gql(self, calls):
        self.gql_calls.extend(calls)
        return [{"data": {"streamPlaybackAccessToken": {
            "value": "tok1", "signature": "sig1",
        }}}]

    def dashboard(self):
        return {}, {}


class FakeEngine:
    def __init__(self, mode: str, *, healthy: bool = True) -> None:
        self.name = mode
        self.alive = healthy
        self.stopped = False

    def start(self, platform, login):
        return None

    def stop(self):
        self.stopped = True

    def healthy(self):
        return self.alive


def test_playlist_urls_and_spade_payload():
    master = playlist_urls(MASTER, "https://usher.ttvnw.net/live.m3u8", master=True)
    assert master == ["https://video.example/hi.m3u8", "https://usher.ttvnw.net/low.m3u8"]
    assert playlist_urls("not a playlist\nhttps://x/y.ts", "https://x/") == []
    assert playlist_urls("#EXTM3U\n#EXTINF:2,\nhttps://user:pass@x/y.ts", "https://x/") == []
    form = spade_data(
        broadcast_id="10001", channel_id="563445803", login="momoseventh",
        game="Dead by Daylight", game_id="491487", user_id="656787990",
        client_time="2026-12-24T10:00:00.000Z",
    )
    events = json.loads(base64.b64decode(form["data"]))
    assert events[0]["event"] == "minute-watched"
    prop = events[0]["properties"]
    assert prop["broadcast_id"] == "10001" and prop["user_id"] == 656787990
    assert prop["channel"] == "momoseventh" and prop["minutes_logged"] == 1


def test_poll_heads_new_segments_without_downloading_media():
    clock = [1000.0]
    stub = StubClient()
    engine = TwitchHeartbeatEngine(
        client=stub, clock=lambda: clock[0], poll_interval=3600.0, stale_after=45.0
    )
    engine.start(Platform.TWITCH, "momoseventh")
    try:
        assert engine.poll() is True
        assert engine.healthy() is True
        calls = stub._client.calls
        heads = [u for m, u in calls if m == "HEAD"]
        assert heads == ["https://seg.example/s1.ts", "https://seg.example/s2.ts"]
        assert not any(m == "GET" and u.endswith(".ts") for m, u in calls), "media body downloaded"
        posts = [u for m, u in calls if m == "POST"]
        assert posts == ["https://beacon.twitch.tv/track"], posts
        assert stub.gql_calls[0]["operation"] == "PlaybackAccessToken"

        # Second poll: same segments -> no repeat HEAD, no second Spade yet.
        stub._client.calls.clear()
        assert engine.poll() is True
        assert not any(m == "HEAD" for m, u in stub._client.calls)
        assert not any(m == "POST" for m, u in stub._client.calls)

        # A minute later: Spade telemetry fires again.
        clock[0] += 60
        assert engine.poll() is True
        assert len([u for m, u in stub._client.calls if m == "POST"]) == 1

        # New broadcast -> seen segments cleared and HEADed again.
        clock[0] += 60
        stub.broadcast = "10002"
        stub._client.calls.clear()
        assert engine.poll() is True
        assert len([u for m, u in stub._client.calls if m == "HEAD"]) == 2
    finally:
        engine.stop()


def test_poll_failure_marks_unhealthy():
    clock = [1000.0]
    stub = StubClient(segment_status=404)
    engine = TwitchHeartbeatEngine(client=stub, clock=lambda: clock[0], stale_after=10.0)
    engine.start(Platform.TWITCH, "momoseventh")
    try:
        assert engine.poll() is False
        assert engine.healthy() is True     # short grace
        clock[0] += 20
        assert engine.healthy() is False
        assert "segment" in engine.detail().lower()
    finally:
        engine.stop()


def _seed(store: Store) -> None:
    store.upsert_campaign(Campaign(
        platform=Platform.TWITCH, campaign_id="tc1", name="DbD | Terrifier",
        slug="dead-by-daylight", ends_at="2027-01-05T00:00:00Z",
        rewards=[Reward(reward_id="tr1", name="Charm", minutes_required=60, minutes_mined=10)],
        channels=[Channel(platform=Platform.TWITCH, campaign_id="tc1",
                          login="momoseventh", live=True, viewers=500)],
    ))


def _setup_miner(*, heartbeat: bool = True, healthy: bool = True):
    path = auth.session_path(Platform.TWITCH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    store = Store(Path(tempfile.mkdtemp()) / "hb.db")
    _seed(store)
    data = copy.deepcopy(DEFAULT_CONFIG)
    data["watchlist"] = ["twitch:DbD | Terrifier"]
    data["engine"] = "auto"
    data["miner"]["twitch_heartbeat"] = heartbeat
    data["miner"]["warmup_s"] = 10
    cfg = Config(data)
    created: list[FakeEngine] = []
    modes: list[str] = []

    def factory(mode: str):
        modes.append(mode)
        eng = FakeEngine(mode, healthy=healthy)
        created.append(eng)
        return eng

    clock = [1000.0]
    miner = Miner(store, cfg, engine_factory=factory, clock=lambda: clock[0],
                  platform_filter=Platform.TWITCH)
    return store, cfg, miner, clock, modes, created


def test_miner_falls_back_on_stalled_progress():
    store, cfg, miner, clock, modes, created = _setup_miner()
    status = miner.tick()
    assert status.state is State.WATCHING
    assert modes == ["twitch_heartbeat"], modes
    assert "twitch_heartbeat" in status.detail

    # Warmup + grace + 4 minutes without official progress -> switch to real playback.
    clock[0] += 60 + 120 + 4 * 60
    status = miner.tick()
    assert status.state is State.WATCHING
    assert modes[-1] == "auto", modes
    assert "心跳已回退" in status.detail
    assert created[-2].stopped is True
    assert store.cooldown_until(Platform.TWITCH, "momoseventh") is None
    rows = store.conn.execute("SELECT kind, detail FROM decisions WHERE kind='heartbeat_fallback'").fetchall()
    assert rows and "progress_stalled" in rows[0]["detail"]


def test_miner_falls_back_on_unhealthy_heartbeat():
    store, cfg, miner, clock, modes, created = _setup_miner()
    miner.tick()
    assert modes == ["twitch_heartbeat"]
    created[-1].alive = False
    clock[0] += 61
    for _ in range(int(cfg.miner.get("unhealthy_ticks", 2))):
        miner.tick()
    assert modes[-1] == "auto", modes
    assert miner.status.state is State.WATCHING
    rows = store.conn.execute("SELECT kind, detail FROM decisions WHERE kind='heartbeat_fallback'").fetchall()
    assert rows and "heartbeat_unhealthy" in rows[0]["detail"]


def test_heartbeat_can_be_disabled():
    store, cfg, miner, clock, modes, created = _setup_miner(heartbeat=False)
    status = miner.tick()
    assert status.state is State.WATCHING
    assert modes == ["auto"], modes


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL TWITCH HEARTBEAT TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
