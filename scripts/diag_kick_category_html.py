"""Does the Kick category page carry live-channel data we can parse over plain HTTP?

Run: .venv\\Scripts\\python.exe scripts/diag_kick_category_html.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient


def main() -> int:
    client = KickClient()
    for url in ("https://kick.com/category/rust", "https://kick.com/browse?sort=viewers_high_to_low"):
        response = client._client.get(url)
        html = response.text
        print(f"[{response.status_code}] {url}  bytes={len(html)}")
        for marker in ("__NEXT_DATA__", "livestream", "viewer_count", "channel", "slug"):
            print(f"   {marker:16} occurrences: {len(re.findall(marker, html))}")
        match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if match:
            blob = match.group(1)
            print(f"   __NEXT_DATA__ json bytes: {len(blob)}")
            for key in ("livestreams", "featured", "channels", "category"):
                print(f"     contains {key!r}: {key in blob}")
        else:
            print("   no __NEXT_DATA__ script found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
