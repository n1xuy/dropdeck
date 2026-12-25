"""Offline self-test of the Kick viewer-WebSocket engine and its fallback.

Run: .venv\\Scripts\\python.exe scripts\\selftest_kick_websocket.py
"""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import auth
from dropdeck.config import Config, DEFAULT_CONFIG
from dropdeck.kick_websocket import KickWebSocketEngine, KickWebSocketError
from dropdeck.miner import Miner, State
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.store import Store


class Resp:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload) if payload is not None else ""

    def json(self):
        return self._payload


class StubHttp:
    def __init__(self, live: bool = True) -> None:
        self.live = live
        self.urls: list[str] = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        if "/channels/" in url:
            return Resp({"id": 30986461, "livestream": {
                "id": 145277176, "is_live": True}} if self.live else {"id": 30986461, "livestream": None})
        if "/settings/global" in url:
            return Resp({"events": {"tracking.user.watch.livestream": {"interval": 120}}})
        if "/viewer/v1/token" in url:
            return Resp({"data": {"token": "tok123"}})
        raise AssertionError(f"unexpected GET {url}")

    def close(self):
        return None


class StubWS:
    """Records every outgoing frame; raises after `fail_after` recvs if set."""

    def __init__(self, sent: list[str], fail_after: int | None = None) -> None:
        self.sent = sent
        self.fail_after = fail_after
        self.recvs = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def send(self, payload: str) -> None:
        self.sent.append(payload)

    def recv(self, timeout=None):
        self.recvs += 1
        if self.fail_after is not None and self.recvs > self.fail_after:
            raise ConnectionError("simulated drop")
        raise TimeoutError

    def close(self):
        return None


def _engine(stub: StubHttp, sent: list[str], **kwargs):
    return KickWebSocketEngine(http_client=stub, ws_connect=lambda *a, **k: StubWS(sent), **kwargs)


def test_engine_sends_protocol_messages_without_video():
    stub = StubHttp()
    sent: list[str] = []
    engine = _engine(stub, sent, watch_interval=0.12, handshake_every=0.06,
                     ping_every=0.06, recv_timeout=0.01, channel_recheck=10.0)
    engine.start(Platform.KICK, "danikongi")
    try:
        deadline = time.time() + 2.0
        while time.time() < deadline and sum(
            json.loads(m).get("type") == "user_event" for m in sent
        ) < 2:
            time.sleep(0.02)
        assert engine.healthy() is True
        assert "WebSocket" in engine.detail()
        frames = [json.loads(m) for m in sent]
        handshakes = [f for f in frames if f["type"] == "channel_handshake"]
        pings = [f for f in frames if f["type"] == "ping"]
        watches = [f for f in frames if f["type"] == "user_event"]
        assert handshakes and pings and len(watches) >= 2
        assert handshakes[0]["data"]["message"]["channelId"] == 30986461
        msg = watches[0]["data"]["message"]
        assert msg["name"] == "tracking.user.watch.livestream"
        assert msg["channel_id"] == 30986461 and msg["livestream_id"] == 145277176
        # The first three frames are the opening sequence handshake, ping, watch.
        assert [f["type"] for f in frames[:3]] == ["channel_handshake", "ping", "user_event"]
    finally:
        engine.stop()
    assert engine.healthy() is False


def test_offline_channel_refuses_to_start():
    stub = StubHttp(live=False)
    engine = _engine(stub, [], watch_interval=0.12)
    try:
        engine.start(Platform.KICK, "danikongi")
        raise AssertionError("offline channel should not start")
    except KickWebSocketError as exc:
        assert "未开播" in str(exc)


def test_reconnects_after_drop():
    stub = StubHttp()
    sent: list[str] = []
    connects = []

    def factory(url, **kwargs):
        connects.append(url)
        return StubWS(sent, fail_after=2 if len(connects) == 1 else None)

    engine = KickWebSocketEngine(
        http_client=stub, ws_connect=factory, watch_interval=0.1,
        handshake_every=0.05, ping_every=0.05, reconnect_backoff=0.05,
        max_backoff=0.1, recv_timeout=0.01, channel_recheck=10.0,
    )
    engine.start(Platform.KICK, "danikongi")
    try:
        deadline = time.time() + 2.0
        while time.time() < deadline and len(connects) < 2:
            time.sleep(0.02)
        assert len(connects) >= 2, connects
        assert all(u.startswith("wss://websockets.kick.com/viewer/v1/connect?token=tok123") for u in connects)
    finally:
        engine.stop()


def _seed(store: Store) -> None:
    store.upsert_campaign(Campaign(
        platform=Platform.KICK, campaign_id="kc1", name="Rustmas 2026",
        slug="rust", ends_at="2027-01-05T00:00:00Z",
        rewards=[Reward(reward_id="kr1", name="Box", minutes_required=120, minutes_mined=10)],
        channels=[Channel(platform=Platform.KICK, campaign_id="kc1",
                          login="danikongi", live=True, viewers=500)],
    ))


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


def _setup_miner(*, websocket: bool = True, healthy: bool = True):
    path = auth.session_path(Platform.KICK)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    store = Store(Path(tempfile.mkdtemp()) / "kws.db")
    _seed(store)
    data = copy.deepcopy(DEFAULT_CONFIG)
    data["watchlist"] = ["kick:Rustmas 2026"]
    data["engine"] = "auto"
    data["miner"]["kick_websocket"] = websocket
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
                  platform_filter=Platform.KICK)
    return store, cfg, miner, clock, modes, created


def test_miner_falls_back_on_stalled_progress():
    store, cfg, miner, clock, modes, created = _setup_miner()
    status = miner.tick()
    assert status.state is State.WATCHING
    assert modes == ["kick_websocket"], modes
    assert "kick_websocket" in status.detail
    clock[0] += 60 + 120 + 4 * 60
    status = miner.tick()
    assert status.state is State.WATCHING
    assert modes[-1] == "auto", modes
    assert "心跳已回退" in status.detail
    assert created[-2].stopped is True
    assert store.cooldown_until(Platform.KICK, "danikongi") is None
    rows = store.conn.execute("SELECT detail FROM decisions WHERE kind='heartbeat_fallback'").fetchall()
    assert rows and "progress_stalled" in rows[0]["detail"]


def test_miner_falls_back_on_unhealthy_websocket():
    store, cfg, miner, clock, modes, created = _setup_miner()
    miner.tick()
    assert modes == ["kick_websocket"]
    created[-1].alive = False
    clock[0] += 61
    for _ in range(int(cfg.miner.get("unhealthy_ticks", 2))):
        miner.tick()
    assert modes[-1] == "auto", modes
    assert miner.status.state is State.WATCHING
    rows = store.conn.execute("SELECT detail FROM decisions WHERE kind='heartbeat_fallback'").fetchall()
    assert rows and "heartbeat_unhealthy" in rows[0]["detail"]


def test_kick_websocket_can_be_disabled():
    store, cfg, miner, clock, modes, created = _setup_miner(websocket=False)
    status = miner.tick()
    assert status.state is State.WATCHING
    assert modes == ["auto"], modes


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL KICK WEBSOCKET TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
