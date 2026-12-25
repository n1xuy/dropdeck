"""Offline self-test: pure-Python watch engine (Twitch segment HEAD + Kick viewer WS).

Run: .venv\\Scripts\\python.exe scripts\\selftest_http_engine.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class FakeResponse:
    def __init__(self, status_code: int = 200, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


class FakeHttp:
    """Stands in for client._client: master playlist, then variant playlists, then HEADs."""

    def __init__(self) -> None:
        self.headed: list[str] = []
        self.variant_calls = 0
        self.on_head = None

    def get(self, url: str, params: dict | None = None) -> FakeResponse:
        if "usher.ttvnw.net" in url:
            assert params and params.get("sig") == "sig" and params.get("token") == "tok"
            return FakeResponse(200, (
                "#EXTM3U\n"
                "#EXT-X-STREAM-INF:BANDWIDTH=6000000\n"
                "https://cdn.example/high.m3u8\n"
                "#EXT-X-STREAM-INF:BANDWIDTH=200000\n"
                "https://cdn.example/low.m3u8\n"
            ))
        self.variant_calls += 1
        if self.variant_calls == 1:
            return FakeResponse(200, (
                "#EXTM3U\n#EXTINF:2.0,\nseg1.ts\n#EXTINF:2.0,\nseg2.ts\n"
            ))
        return FakeResponse(200, (
            "#EXTM3U\n#EXTINF:2.0,\nseg2.ts\n#EXTINF:2.0,\nhttps://cdn.example/seg3.ts\n"
        ))

    def head(self, url: str) -> FakeResponse:
        self.headed.append(url)
        if self.on_head:
            self.on_head(url)
        return FakeResponse(200)


class FakeTwitchClient:
    def __init__(self, http: FakeHttp) -> None:
        self._client = http

    def gql(self, calls):
        call = calls[0]
        assert call["operation"] == "PlaybackAccessToken"
        assert call["variables"]["login"] == "streamer"
        return [{"data": {"streamPlaybackAccessToken": {"value": "tok", "signature": "sig"}}}]


def test_parse_master_variants():
    from dropdeck.http_watch import parse_master_variants
    master = (
        "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nhttps://a/high.m3u8\n"
        "#EXT-X-STREAM-INF:BANDWIDTH=2\nhttps://a/low.m3u8\n"
    )
    assert parse_master_variants(master) == ["https://a/high.m3u8", "https://a/low.m3u8"]
    assert parse_master_variants("<html>not a playlist</html>") == []
    print("  ok  test_parse_master_variants")


def test_parse_variant_segments():
    from dropdeck.http_watch import parse_variant_segments
    playlist = (
        "#EXTM3U\n#EXT-X-TARGETDURATION:2\n"
        "#EXTINF:2.0,\nseg1.ts\n#EXTINF:2.0,\nhttps://cdn/seg2.ts\n"
        "#EXT-X-ENDLIST\n"
    )
    assert parse_variant_segments(playlist, "https://cdn/variant/low.m3u8") == [
        "https://cdn/variant/seg1.ts", "https://cdn/seg2.ts"]
    assert parse_variant_segments("garbage", "https://cdn/x") == []
    print("  ok  test_parse_variant_segments")


def test_twitch_watch_loop_heads_new_segments_once():
    from dropdeck.http_watch import twitch_watch_loop

    async def run() -> None:
        http = FakeHttp()
        client = FakeTwitchClient(http)
        stop = asyncio.Event()
        cycles: list[bool] = []
        http.on_head = lambda url: stop.set() if url.endswith("seg3.ts") else None
        await asyncio.wait_for(
            twitch_watch_loop(client, "streamer", stop, cycles.append, segment_interval_s=0.01),
            timeout=5,
        )
        assert http.headed == [
            "https://cdn.example/seg1.ts",
            "https://cdn.example/seg2.ts",
            "https://cdn.example/seg3.ts",
        ], http.headed
        assert cycles and all(cycles), cycles

    asyncio.run(run())
    print("  ok  test_twitch_watch_loop_heads_new_segments_once")


class FakeTokenResponse:
    status_code = 200

    def json(self):
        return {"data": {"token": "ws-token"}}


class FakeCookie:
    def __init__(self, name, value):
        self.name = name
        self.value = value


class FakeKickInner:
    def __init__(self):
        import httpx
        self.headers = {"User-Agent": "test-UA"}
        self.cookies = httpx.Cookies({"session_token": "sess"})


class FakeKickClient:
    def __init__(self, offline_after: int | None = None):
        self.inner = FakeKickInner()
        self._client = self.inner
        self.calls = 0
        self.offline_after = offline_after

    def channel(self, login):
        self.calls += 1
        if self.offline_after is not None and self.calls > self.offline_after:
            return {"id": 123, "livestream": {"id": 456, "is_live": False}}
        return {"id": 123, "livestream": {"id": 456, "is_live": True}}


class FakeWS:
    def __init__(self):
        self.sent: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def send(self, data):
        import json
        self.sent.append(json.loads(data))

    async def recv(self):
        await asyncio.sleep(0.005)
        return '{"type":"pong"}'


def test_kick_payload_shapes():
    from dropdeck.http_watch import kick_watch_payloads
    handshake, ping, event = kick_watch_payloads(123, 456)
    assert handshake == {"type": "channel_handshake",
                         "data": {"message": {"channelId": 123}}}
    assert ping == {"type": "ping"}
    assert event == {"type": "user_event", "data": {"message": {
        "name": "tracking.user.watch.livestream",
        "channel_id": 123, "livestream_id": 456}}}
    print("  ok  test_kick_payload_shapes")


def test_kick_watch_loop_sends_sequence():
    from dropdeck import http_watch

    original_get = http_watch.httpx.get
    http_watch.httpx.get = lambda *a, **k: FakeTokenResponse()
    try:
        async def run() -> None:
            ws = FakeWS()
            client = FakeKickClient()
            stop = asyncio.Event()
            cycles: list[bool] = []
            task = asyncio.create_task(http_watch.kick_watch_loop(
                client, "streamer", stop, cycles.append,
                watch_interval_s=0.25, step_interval_s=0.05,
                ws_factory=lambda url, headers: ws,
            ))
            await asyncio.sleep(0.65)
            stop.set()
            await asyncio.wait_for(task, timeout=5)
            types = [m.get("type") for m in ws.sent]
            assert "channel_handshake" in types and "ping" in types, types
            assert len(types) >= 2
            events = [m for m in ws.sent if m.get("type") == "user_event"]
            assert events, ws.sent
            msg = events[0]["data"]["message"]
            assert msg["channel_id"] == 123 and msg["livestream_id"] == 456
            assert any(cycles), cycles

        asyncio.run(run())
    finally:
        http_watch.httpx.get = original_get
    print("  ok  test_kick_watch_loop_sends_sequence")


def test_kick_watch_loop_handles_duplicate_cookie_names():
    """Kick's session jar has duplicate __cf_bm cookies (different domains); building
    the websocket Cookie header must not raise httpx.CookieConflict."""
    from dropdeck import http_watch

    original_get = http_watch.httpx.get
    http_watch.httpx.get = lambda *a, **k: FakeTokenResponse()
    try:
        async def run() -> None:
            ws = FakeWS()
            client = FakeKickClient()
            client.inner.cookies.set("__cf_bm", "a", domain=".kick.com")
            client.inner.cookies.set("__cf_bm", "b", domain="kick.com")
            stop = asyncio.Event()
            cycles: list[bool] = []
            task = asyncio.create_task(http_watch.kick_watch_loop(
                client, "streamer", stop, cycles.append,
                watch_interval_s=0.2, step_interval_s=0.05,
                ws_factory=lambda url, headers: ws,
            ))
            await asyncio.sleep(0.4)
            stop.set()
            await asyncio.wait_for(task, timeout=5)
            assert any(m.get("type") == "user_event" for m in ws.sent), ws.sent
            assert any(cycles), cycles

        asyncio.run(run())
    finally:
        http_watch.httpx.get = original_get
    print("  ok  test_kick_watch_loop_handles_duplicate_cookie_names")


def test_kick_watch_loop_stops_when_channel_offline():
    from dropdeck import http_watch

    original_get = http_watch.httpx.get
    http_watch.httpx.get = lambda *a, **k: FakeTokenResponse()
    try:
        async def run() -> None:
            ws = FakeWS()
            client = FakeKickClient(offline_after=1)
            stop = asyncio.Event()
            cycles: list[bool] = []
            await asyncio.wait_for(http_watch.kick_watch_loop(
                client, "streamer", stop, cycles.append,
                watch_interval_s=0.15, step_interval_s=0.05,
                ws_factory=lambda url, headers: ws,
            ), timeout=5)
            assert cycles and cycles[-1] is False, cycles
            assert not stop.is_set(), "loop must exit on its own when the channel goes offline"

        asyncio.run(run())
    finally:
        http_watch.httpx.get = original_get
    print("  ok  test_kick_watch_loop_stops_when_channel_offline")


def test_make_engine_auto_is_http():
    from dropdeck import engine as engine_mod
    assert engine_mod.make_engine("auto").name == "http"
    assert engine_mod.make_engine("http").name == "http"
    assert not hasattr(engine_mod, "BrowserEngine")
    try:
        engine_mod.make_engine("browser")
    except ValueError:
        pass
    else:
        raise AssertionError("browser engine should be removed")
    print("  ok  test_make_engine_auto_is_http")


def test_browser_heartbeat_modules_removed():
    root = Path(__file__).resolve().parent.parent / "dropdeck"
    for name in ("shared_browser.py", "twitch_heartbeat.py", "kick_websocket.py"):
        assert not (root / name).exists(), f"{name} should be deleted"
    print("  ok  test_browser_heartbeat_modules_removed")


def test_http_engine_lifecycle():
    from dropdeck import engine as engine_mod
    from dropdeck.models import Platform

    original = engine_mod._http_runner

    async def fake_runner(platform, login, stop, on_cycle):
        while not stop.is_set():
            on_cycle(True)
            await asyncio.sleep(0.03)

    engine_mod._http_runner = fake_runner
    try:
        eng = engine_mod.HttpEngine(stale_after_s=0.3)
        eng.start(Platform.TWITCH, "streamer")
        time.sleep(0.15)
        assert eng.healthy() is True
        eng.stop()
        assert eng.healthy() is False
        assert eng.challenged() is False
    finally:
        engine_mod._http_runner = original
    print("  ok  test_http_engine_lifecycle")


def test_http_engine_unhealthy_without_cycles():
    from dropdeck import engine as engine_mod
    from dropdeck.models import Platform

    original = engine_mod._http_runner

    async def silent_runner(platform, login, stop, on_cycle):
        while not stop.is_set():
            await asyncio.sleep(0.02)

    engine_mod._http_runner = silent_runner
    try:
        eng = engine_mod.HttpEngine(stale_after_s=0.15)
        eng.start(Platform.KICK, "streamer")
        time.sleep(0.25)
        assert eng.healthy() is False
        eng.stop()
    finally:
        engine_mod._http_runner = original
    print("  ok  test_http_engine_unhealthy_without_cycles")


def test_http_engine_challenged_false():
    from dropdeck.engine import HttpEngine
    assert HttpEngine().challenged() is False
    print("  ok  test_http_engine_challenged_false")


def test_actions_accept_http_engine_setting():
    from dropdeck.actions import apply_settings
    from dropdeck.config import Config
    cfg = Config()
    out = apply_settings(cfg, {"engine": "http"})
    assert cfg.engine == "http", out
    assert Config.load().engine == "http"
    print("  ok  test_actions_accept_http_engine_setting")


def test_http_runner_bridges_threading_stop_to_asyncio_event():
    """HttpEngine passes a threading.Event; the async watch loops expect an asyncio.Event."""
    import threading
    from dropdeck import engine as engine_mod, http_watch
    from dropdeck import clients as clients_mod
    from dropdeck.models import Platform

    original_loop = http_watch.twitch_watch_loop
    original_client = clients_mod.TwitchClient
    seen = {"ran": False, "stopped": False}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

    async def fake_loop(client, login, stop_event, on_cycle):
        seen["ran"] = True
        assert isinstance(stop_event, asyncio.Event), type(stop_event)
        await asyncio.wait_for(stop_event.wait(), timeout=2)
        seen["stopped"] = True

    http_watch.twitch_watch_loop = fake_loop
    clients_mod.TwitchClient = FakeClient
    stop = threading.Event()
    marks: list[bool] = []
    try:
        def trigger():
            time.sleep(0.2)
            stop.set()
        threading.Thread(target=trigger, daemon=True).start()
        asyncio.run(engine_mod._http_runner(Platform.TWITCH, "streamer", stop, marks.append))
    finally:
        http_watch.twitch_watch_loop = original_loop
        clients_mod.TwitchClient = original_client
    assert seen["ran"] and seen["stopped"], seen
    print("  ok  test_http_runner_bridges_threading_stop_to_asyncio_event")


def main() -> int:
    test_parse_master_variants()
    test_parse_variant_segments()
    test_twitch_watch_loop_heads_new_segments_once()
    test_kick_payload_shapes()
    test_kick_watch_loop_sends_sequence()
    test_kick_watch_loop_handles_duplicate_cookie_names()
    test_kick_watch_loop_stops_when_channel_offline()
    test_make_engine_auto_is_http()
    test_browser_heartbeat_modules_removed()
    test_http_engine_lifecycle()
    test_http_engine_unhealthy_without_cycles()
    test_http_engine_challenged_false()
    test_actions_accept_http_engine_setting()
    test_http_runner_bridges_threading_stop_to_asyncio_event()
    print("\nALL HTTP ENGINE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
