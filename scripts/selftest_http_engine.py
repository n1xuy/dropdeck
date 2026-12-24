"""Offline self-test: pure-Python watch engine (Twitch segment HEAD + Kick viewer WS).

Run: .venv\\Scripts\\python.exe scripts\\selftest_http_engine.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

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


def main() -> int:
    test_parse_master_variants()
    test_parse_variant_segments()
    test_twitch_watch_loop_heads_new_segments_once()
    print("\nALL HTTP ENGINE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
