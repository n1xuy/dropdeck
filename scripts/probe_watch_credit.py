"""Live probe: watch a live Kick channel with BrowserEngine and log whether drop
progress (Rustmas 2026 progress_units) actually moves.

Run: .venv\\Scripts\\python.exe scripts\\probe_watch_credit.py [minutes]
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient
from dropdeck.engine import BrowserEngine
from dropdeck.models import Platform


def rustmas_units() -> int | None:
    client = KickClient()
    for campaign in client.progress().get("data") or []:
        if campaign.get("name") == "Rustmas 2026":
            return campaign.get("progress_units")
    return None


def main() -> int:
    minutes = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    client = KickClient()
    streams = client.category_livestreams(13, limit=5)
    slug = (streams[0].get("channel") or {}).get("slug")
    print(f"[{time.strftime('%H:%M:%S')}] watching {slug}", flush=True)
    engine = BrowserEngine()
    engine.start(Platform.KICK, slug)
    try:
        print(f"[{time.strftime('%H:%M:%S')}] start units={rustmas_units()}", flush=True)
        for i in range(minutes):
            time.sleep(60)
            units = rustmas_units()
            print(f"[{time.strftime('%H:%M:%S')}] t+{i + 1}m healthy={engine.healthy()} "
                  f"challenged={engine.challenged()} units={units}", flush=True)
    finally:
        engine.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
