"""Find the Kick endpoint that lists live channels in a category (for "watch anyone" drops).

Run: .venv\\Scripts\\python.exe scripts/diag_kick_category.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient

CANDIDATES = [
    "https://kick.com/api/v2/categories/rust/livestreams?limit=20",
    "https://kick.com/api/v1/categories/rust/livestreams?limit=20",
    "https://kick.com/api/v1/categories/rust",
    "https://kick.com/stream/livestreams?category=rust&limit=20",
    "https://web.kick.com/api/v1/categories/rust/livestreams?limit=20",
]


def main() -> int:
    client = KickClient()
    for url in CANDIDATES:
        try:
            response = client._client.get(url)
        except Exception as exc:  # noqa: BLE001
            print(f"[ERR ] {url}: {type(exc).__name__}")
            continue
        body = response.text
        print(f"[{response.status_code}] {url}  bytes={len(body)}")
        if response.status_code != 200:
            continue
        try:
            payload = response.json()
        except json.JSONDecodeError:
            print(f"       non-JSON, starts: {body[:80]!r}")
            continue
        if isinstance(payload, dict):
            print(f"       keys: {sorted(payload.keys())[:8]}")
            data = payload.get("data") or payload.get("livestreams")
        else:
            data = payload
        if isinstance(data, list):
            print(f"       items: {len(data)}")
            if data and isinstance(data[0], dict):
                sample = data[0]
                print(f"       sample keys: {sorted(sample.keys())[:12]}")
                channel = sample.get("channel") or {}
                print(f"       channel slug: {(channel.get('slug') or sample.get('slug'))!r} "
                      f"category: {((channel.get('categories') or [{}])[0] or {}).get('slug')!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
