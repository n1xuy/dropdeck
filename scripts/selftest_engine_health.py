"""Live self-test: BrowserEngine must report healthy while the stream video is playing.

Uses a live Kick channel from the Rust category (requires the Kick session).

Run: .venv\\Scripts\\python.exe scripts\\selftest_engine_health.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient
from dropdeck.engine import BrowserEngine
from dropdeck.models import Platform


def main() -> int:
    try:
        client = KickClient()
    except Exception as exc:  # noqa: BLE001 - live test; skip without a session
        print(f"skipped (no session): {exc}")
        return 0
    streams = client.category_livestreams(13, limit=5)
    if not streams:
        print("no live Rust channels right now")
        return 2
    slug = (streams[0].get("channel") or {}).get("slug")
    print(f"watching live channel: {slug}")

    engine = BrowserEngine()
    engine.start(Platform.KICK, slug)
    try:
        state: dict = {}
        healthy = False
        deadline = time.time() + 35
        while time.time() < deadline:
            time.sleep(3)
            state = engine.video_state()
            healthy = engine.healthy()
            if healthy:
                break
        print("video_state:", state)
        print("healthy:", healthy)
    finally:
        engine.stop()

    assert state.get("found"), "no <video> element on the channel page"
    # a page can carry ad/preview <video> elements; healthy() checks that *some* plays
    assert healthy, "healthy() must be True while the video is playing"
    print("\nENGINE HEALTH TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
