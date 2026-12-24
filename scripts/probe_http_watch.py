"""Live probe: can a pure-Python watch engine earn watch time on Twitch and Kick?

Twitch: PlaybackAccessToken -> usher master playlist -> HEAD each new media segment.
Kick:   viewer websocket (token -> channel_handshake/ping -> tracking.user.watch.livestream).

Run: .venv\\Scripts\\python.exe scripts\\probe_http_watch.py [minutes]
"""

from __future__ import annotations

import asyncio
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient, TwitchClient
from dropdeck.discover import _twitch_progress

TWITCH_LOGIN = "swehyt"
TWITCH_CAMPAIGN = "1a1d232c-5459-4fc7-95df-112928339a2e"
KICK_LOGIN = "fiisiix"
PLAYBACK_HASH = "ed230aa1e33e07eebb8928504583da78a5173989fadfb1ac94be06a04f3cdbe9"
KICK_CLIENT_TOKEN = "e1393935a959b4020a4491574f6490129f678acdaa92760471263db43487f823"


def twitch_minutes(client: TwitchClient) -> int | None:
    try:
        inv, _dash = client.dashboard()
        progress, _claimed, _earned = _twitch_progress(inv)
        drops = progress.get(TWITCH_CAMPAIGN) or {}
        minutes = [int(d.get("minutes") or 0) for d in drops.values()]
        return max(minutes) if minutes else 0
    except Exception as exc:  # noqa: BLE001
        print(f"[twitch] progress error: {exc}", flush=True)
        return None


def kick_units(client: KickClient) -> int | None:
    try:
        raw = client.progress()
        data = raw.get("data") if isinstance(raw, dict) else raw
        for camp in data or []:
            if "ROTK" in str(camp.get("name") or ""):
                return int(camp.get("progress_units") or 0)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[kick] progress error: {exc}", flush=True)
        return None


async def twitch_loop(client: TwitchClient, stop: asyncio.Event) -> None:
    client.hashes["PlaybackAccessToken"] = PLAYBACK_HASH
    block = client.gql([{
        "operation": "PlaybackAccessToken",
        "variables": {"isLive": True, "isVod": False, "login": TWITCH_LOGIN,
                      "platform": "web", "playerType": "site", "vodID": ""},
    }])
    block = block[0] if isinstance(block, list) else block
    tok = (((block or {}).get("data") or {}).get("streamPlaybackAccessToken")) or {}
    if not tok.get("value"):
        print("[twitch] no playback token:", str(block)[:200], flush=True)
        return
    master_url = f"https://usher.ttvnw.net/api/channel/hls/{TWITCH_LOGIN}.m3u8"
    r = await asyncio.to_thread(client._client.get, master_url,
                                params={"sig": tok["signature"], "token": tok["value"]})
    print(f"[twitch] master playlist HTTP {r.status_code}", flush=True)
    if r.status_code != 200:
        print("[twitch] master body:", r.text[:200], flush=True)
        return
    variants = [line.strip() for line in r.text.splitlines() if line.strip().startswith("http")]
    if not variants:
        print("[twitch] no variants in master", flush=True)
        return
    variant = variants[-1]  # lowest bandwidth variant (or audio-only)
    print(f"[twitch] variant: {variant[:90]}...", flush=True)
    seen: set[str] = set()
    while not stop.is_set():
        try:
            p = await asyncio.to_thread(client._client.get, variant)
            if p.status_code != 200:
                print(f"[twitch] playlist HTTP {p.status_code}", flush=True)
                await asyncio.sleep(5)
                continue
            urls = []
            pending = False
            for line in p.text.splitlines():
                s = line.strip()
                if s.startswith("#EXTINF:"):
                    pending = True
                elif pending and s and not s.startswith("#"):
                    urls.append(urljoin(variant, s))
                    pending = False
            new = [u for u in urls if u not in seen]
            ok = 0
            for u in new:
                seen.add(u)
                try:
                    h = await asyncio.to_thread(client._client.head, u)
                    if h.status_code == 200:
                        ok += 1
                except Exception as exc:  # noqa: BLE001
                    print(f"[twitch] segment err: {exc}", flush=True)
            if new:
                print(f"[twitch] {time.strftime('%H:%M:%S')} HEAD segments {ok}/{len(new)}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[twitch] loop err: {exc}", flush=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=6)
        except asyncio.TimeoutError:
            pass


async def kick_loop(client: KickClient, stop: asyncio.Event) -> None:
    try:
        info = await asyncio.to_thread(client.channel, KICK_LOGIN)
    except Exception as exc:  # noqa: BLE001
        print(f"[kick] channel error: {exc}", flush=True)
        return
    channel_id = info.get("id")
    livestream = info.get("livestream") or {}
    livestream_id = livestream.get("id")
    print(f"[kick] channel id={channel_id} livestream id={livestream_id} live={livestream.get('is_live')}", flush=True)
    if not channel_id or not livestream_id:
        return
    headers = dict(client._client.headers)
    headers["X-Client-Token"] = KICK_CLIENT_TOKEN
    r = await asyncio.to_thread(
        httpx.get, "https://websockets.kick.com/viewer/v1/token",
        headers=headers, cookies=client._client.cookies, timeout=15,
    )
    print(f"[kick] token HTTP {r.status_code}: {r.text[:160]}", flush=True)
    if r.status_code != 200:
        return
    token = ((r.json() or {}).get("data") or {}).get("token")
    if not token:
        return
    import websockets
    cookie_header = "; ".join(f"{c.name}={c.value}" for c in client._client.cookies.jar)
    ws_headers = {
        "Origin": "https://kick.com",
        "User-Agent": headers.get("User-Agent", "Mozilla/5.0"),
        "Cookie": cookie_header,
    }
    url = f"wss://websockets.kick.com/viewer/v1/connect?token={token}"
    try:
        async with websockets.connect(url, additional_headers=ws_headers,
                                      open_timeout=15) as ws:
            print("[kick] websocket connected", flush=True)
            handshake = True
            next_watch = time.time() + 10  # first watch event early so the probe sees credit
            while not stop.is_set():
                if handshake:
                    await ws.send(__import__("json").dumps({
                        "type": "channel_handshake",
                        "data": {"message": {"channelId": channel_id}},
                    }))
                else:
                    await ws.send(__import__("json").dumps({"type": "ping"}))
                handshake = not handshake
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=0.2)
                    print(f"[kick] ws recv: {str(msg)[:140]}", flush=True)
                except asyncio.TimeoutError:
                    pass
                if time.time() >= next_watch:
                    await ws.send(__import__("json").dumps({
                        "type": "user_event",
                        "data": {"message": {
                            "name": "tracking.user.watch.livestream",
                            "channel_id": channel_id,
                            "livestream_id": int(livestream_id),
                        }},
                    }))
                    print(f"[kick] {time.strftime('%H:%M:%S')} sent watch event", flush=True)
                    next_watch = time.time() + 60
                for _ in range(14):
                    if stop.is_set():
                        break
                    await asyncio.sleep(1)
    except Exception as exc:  # noqa: BLE001
        print(f"[kick] websocket error: {type(exc).__name__}: {exc}", flush=True)


async def main(minutes: int) -> int:
    twitch = TwitchClient()
    kick = KickClient()
    print(f"start twitch={twitch_minutes(twitch)} kick={kick_units(kick)}", flush=True)
    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(twitch_loop(twitch, stop)),
        asyncio.create_task(kick_loop(kick, stop)),
    ]
    started = time.time()
    for _ in range(minutes):
        await asyncio.sleep(60)
        print(f"t+{int((time.time() - started) / 60)}m twitch={twitch_minutes(twitch)} "
              f"kick={kick_units(kick)}", flush=True)
    stop.set()
    for t in tasks:
        t.cancel()
    print(f"end twitch={twitch_minutes(twitch)} kick={kick_units(kick)}", flush=True)
    return 0


if __name__ == "__main__":
    mins = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    sys.exit(asyncio.run(main(mins)))
