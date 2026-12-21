"""Dump the real Kick campaign payload shape so the parser matches reality.

Prints keys and scalar values only (no images), for the first campaign.

Run: .venv\\Scripts\\python.exe scripts/diag_kick_shape.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient


def summarise(node, prefix: str = "", depth: int = 0) -> None:
    if depth > 2:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, (dict, list)):
                kind = f"list[{len(value)}]" if isinstance(value, list) else "dict"
                print(f"{prefix}{key}: {kind}")
                if isinstance(value, list) and value:
                    summarise(value[0], prefix + "  ", depth + 1)
                elif isinstance(value, dict):
                    summarise(value, prefix + "  ", depth + 1)
            else:
                text = str(value)
                print(f"{prefix}{key}: {text[:80]}")


def main() -> int:
    client = KickClient()
    payload = client._get("https://web.kick.com/api/v1/drops/campaigns")
    data = payload.get("data") if isinstance(payload, dict) else payload
    print(f"campaigns: {len(data)}")
    if isinstance(payload, dict):
        print(f"top-level keys: {sorted(payload.keys())}")
    first = data[0]
    print("\n--- first campaign ---")
    summarise(first)

    print("\n--- reward[0] ---")
    rewards = first.get("rewards") or []
    if rewards:
        summarise(rewards[0])

    print("\n--- channels[0] ---")
    channels = first.get("channels") or []
    if channels:
        summarise(channels[0])
    else:
        print("no channels key on this campaign")

    print("\n--- campaign names as the parser sees them ---")
    for campaign in data:
        print(f"  id={campaign.get('id')} name={campaign.get('name')!r} "
              f"category={(campaign.get('category') or {}).get('name')!r} "
              f"status={campaign.get('status')!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
