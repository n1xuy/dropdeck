"""Offline self-test: Kick /drops/progress parsing and authenticated client headers.

Run: .venv\\Scripts\\python.exe scripts\\selftest_kick_progress.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck import discover
from dropdeck.clients.kick import KickClient

# Shape observed from GET https://web.kick.com/api/v1/drops/progress
SAMPLE = {
    "data": [
        {
            "id": "01M9XNPQMCG988YK7G7R974AQZ",
            "name": "Rustmas 2026",
            "status": "in progress",
            "progress_units": 172,
            "rewards": [
                {"id": "r-sleigh", "name": "Christmas Sleigh Box",
                 "required_units": 60, "progress": 1, "claimed": True},
                {"id": "r-knife", "name": "Christmas Cookie Knife",
                 "required_units": 120, "progress": 1, "claimed": True},
                {"id": "r-furnace", "name": "Gingerbread Furnace",
                 "required_units": 180, "progress": 0.95555556, "claimed": False},
            ],
        }
    ],
    "message": "Success",
}


def main() -> int:
    progress = discover._kick_reward_progress(SAMPLE)
    print("parsed:", progress)
    assert progress["r-sleigh"] == {"units": 60, "claimed": True}, progress["r-sleigh"]
    assert progress["r-knife"] == {"units": 120, "claimed": True}, progress["r-knife"]
    assert progress["r-furnace"] == {"units": 172, "claimed": False}, progress["r-furnace"]

    session = {
        "cookies": [{"name": "session_token", "value": "tok_abc", "domain": ".kick.com"}],
        "user_agent": "UA",
    }
    client = KickClient(session=session)
    headers = client._client.headers
    print("authorization:", headers.get("authorization"))
    print("x-app-platform:", headers.get("x-app-platform"))
    assert headers.get("authorization") == "Bearer tok_abc"
    assert headers.get("x-app-platform") == "web"

    print("\nALL KICK PROGRESS TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
