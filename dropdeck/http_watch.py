"""Pure-Python watch loops: earn drops watch time without a browser.

Twitch: PlaybackAccessToken -> usher master playlist -> HEAD each new media segment.
Kick:   viewer websocket (token -> channel_handshake/ping -> tracking.user.watch.livestream).
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable
from urllib.parse import urljoin

import httpx

PLAYBACK_HASH = "ed230aa1e33e07eebb8928504583da78a5173989fadfb1ac94be06a04f3cdbe9"
KICK_CLIENT_TOKEN = "e1393935a959b4020a4491574f6490129f678acdaa92760471263db43487f823"
KICK_TOKEN_URL = "https://websockets.kick.com/viewer/v1/token"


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


def kick_watch_payloads(channel_id: Any, livestream_id: Any) -> tuple[dict, dict, dict]:
    """(handshake, ping, watch_event) payloads for Kick's viewer websocket."""
    handshake = {"type": "channel_handshake",
                 "data": {"message": {"channelId": channel_id}}}
    ping = {"type": "ping"}
    event = {"type": "user_event", "data": {"message": {
        "name": "tracking.user.watch.livestream",
        "channel_id": channel_id,
        "livestream_id": int(livestream_id),
    }}}
    return handshake, ping, event


async def kick_watch_loop(client: Any, login: str, stop: asyncio.Event,
                          on_cycle: Callable[[bool], None],
                          watch_interval_s: float = 60.0,
                          step_interval_s: float = 15.0,
                          ws_factory: Callable[[str, dict], Any] | None = None) -> None:
    """Watch a Kick channel through the viewer websocket (no video downloaded)."""
    try:
        info = await asyncio.to_thread(client.channel, login)
    except Exception:  # noqa: BLE001
        on_cycle(False)
        return
    livestream = info.get("livestream") or {}
    channel_id = info.get("id")
    livestream_id = livestream.get("id")
    if not livestream.get("is_live") or not channel_id or not livestream_id:
        on_cycle(False)
        return

    headers = dict(client._client.headers)
    headers["X-Client-Token"] = KICK_CLIENT_TOKEN
    try:
        response = await asyncio.to_thread(
            httpx.get, KICK_TOKEN_URL, headers=headers,
            cookies=client._client.cookies, timeout=15,
        )
    except Exception:  # noqa: BLE001
        on_cycle(False)
        return
    if response.status_code != 200:
        on_cycle(False)
        return
    try:
        token = ((response.json() or {}).get("data") or {}).get("token")
    except Exception:  # noqa: BLE001
        token = None
    if not token:
        on_cycle(False)
        return

    # iterate the jar: .items() raises CookieConflict when names repeat across domains
    cookie_header = "; ".join(f"{c.name}={c.value}" for c in client._client.cookies.jar)
    ws_headers = {
        "Origin": "https://kick.com",
        "User-Agent": headers.get("User-Agent", "Mozilla/5.0"),
        "Cookie": cookie_header,
    }
    url = f"wss://websockets.kick.com/viewer/v1/connect?token={token}"
    if ws_factory is None:
        def ws_factory(u: str, h: dict) -> Any:  # type: ignore[misc]
            import websockets

            return websockets.connect(u, additional_headers=h, open_timeout=15)

    handshake_msg, ping_msg, event_msg = kick_watch_payloads(channel_id, livestream_id)
    try:
        async with ws_factory(url, ws_headers) as ws:
            handshake = True
            now = time.monotonic()
            next_watch = now + watch_interval_s
            next_refresh = now + watch_interval_s
            while not stop.is_set():
                await ws.send(json.dumps(handshake_msg if handshake else ping_msg))
                handshake = not handshake
                try:
                    await asyncio.wait_for(ws.recv(), timeout=0.2)
                except asyncio.TimeoutError:
                    pass
                now = time.monotonic()
                if now >= next_watch:
                    await ws.send(json.dumps(event_msg))
                    on_cycle(True)
                    next_watch = now + watch_interval_s
                if now >= next_refresh:
                    fresh = await asyncio.to_thread(client.channel, login)
                    live = (fresh.get("livestream") or {})
                    if not live.get("is_live") or live.get("id") != livestream_id:
                        on_cycle(False)
                        return
                    next_refresh = now + watch_interval_s
                await _wait(stop, step_interval_s)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        on_cycle(False)
