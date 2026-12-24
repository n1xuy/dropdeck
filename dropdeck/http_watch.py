"""Pure-Python watch loops: earn drops watch time without a browser.

Twitch: PlaybackAccessToken -> usher master playlist -> HEAD each new media segment.
Kick:   viewer websocket (token -> channel_handshake/ping -> tracking.user.watch.livestream).
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable
from urllib.parse import urljoin

PLAYBACK_HASH = "ed230aa1e33e07eebb8928504583da78a5173989fadfb1ac94be06a04f3cdbe9"


def parse_master_variants(text: str) -> list[str]:
    """Variant playlist URLs from a Twitch master playlist, in order."""
    if not text.lstrip().startswith("#EXTM3U"):
        return []
    urls: list[str] = []
    pending = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXT-X-STREAM-INF:"):
            pending = True
        elif pending and line and not line.startswith("#"):
            urls.append(line)
            pending = False
    return urls


def parse_variant_segments(text: str, base_url: str) -> list[str]:
    """Resolve the media segment URLs that follow #EXTINF lines."""
    if not text.lstrip().startswith("#EXTM3U"):
        return []
    urls: list[str] = []
    pending = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF:"):
            pending = True
        elif pending and line and not line.startswith("#"):
            urls.append(urljoin(base_url, line))
            pending = False
    return urls


async def _wait(stop: asyncio.Event, timeout: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=max(0.0, timeout))
    except asyncio.TimeoutError:
        pass


async def twitch_watch_loop(client: Any, login: str, stop: asyncio.Event,
                            on_cycle: Callable[[bool], None],
                            segment_interval_s: float = 6.0) -> None:
    """Poll Twitch's HLS playlist and HEAD every new segment."""
    while not stop.is_set():
        try:
            block = client.gql([{
                "operation": "PlaybackAccessToken",
                "variables": {"isLive": True, "isVod": False, "login": login,
                              "platform": "web", "playerType": "site", "vodID": ""},
            }])
            block = block[0] if isinstance(block, list) else block
            tok = (((block or {}).get("data") or {}).get("streamPlaybackAccessToken")) or {}
            if not tok.get("value") or not tok.get("signature"):
                on_cycle(False)
                await _wait(stop, 5.0)
                continue
            master_url = f"https://usher.ttvnw.net/api/channel/hls/{login}.m3u8"
            response = await asyncio.to_thread(
                client._client.get, master_url,
                params={"sig": tok["signature"], "token": tok["value"]},
            )
            if response.status_code != 200:
                on_cycle(False)
                await _wait(stop, 5.0)
                continue
            variants = parse_master_variants(response.text)
            if not variants:
                on_cycle(False)
                await _wait(stop, 5.0)
                continue
            variant = variants[-1]
            seen: set[str] = set()
            while not stop.is_set():
                playlist = await asyncio.to_thread(client._client.get, variant)
                if playlist.status_code != 200:
                    on_cycle(False)
                    break
                segments = parse_variant_segments(playlist.text, variant)
                new = [url for url in segments if url not in seen]
                ok = 0
                for url in new:
                    seen.add(url)
                    head = await asyncio.to_thread(client._client.head, url)
                    if head.status_code == 200:
                        ok += 1
                on_cycle(bool(new) and ok > 0)
                await _wait(stop, segment_interval_s)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - transient network failure, try again
            on_cycle(False)
            await _wait(stop, 5.0)
