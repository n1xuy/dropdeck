"""Can we get Twitch's persisted-query hashes over plain HTTP, with no browser at all?

Fetches the drops page anonymously, follows its script bundles, and looks for
operationName/sha256Hash pairs baked into the JS.

Run: .venv\\Scripts\\python.exe scripts/probe_hashes_http.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import httpx

TARGETS = ("Inventory", "ViewerDropsDashboard", "DropCampaignDetails", "DropsPage_ClaimDropRewards")

PAIR_A = re.compile(r'operationName\s*:\s*"([A-Za-z0-9_]+)"[^}]{0,300}?sha256Hash\s*:\s*"([a-f0-9]{64})"')
PAIR_B = re.compile(r'sha256Hash\s*:\s*"([a-f0-9]{64})"[^}]{0,300}?operationName\s*:\s*"([A-Za-z0-9_]+)"')

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}


def main() -> int:
    found: dict[str, str] = {}
    scripts: list[str] = []
    with httpx.Client(timeout=30.0, headers=HEADERS, follow_redirects=True) as client:
        for page_url in ("https://www.twitch.tv/drops/campaigns", "https://www.twitch.tv/"):
            try:
                html = client.get(page_url).text
            except Exception as exc:  # noqa: BLE001
                print(f"  page {page_url}: {type(exc).__name__}")
                continue
            found_scripts = re.findall(r'src="(https://[^"]+?\.js)"', html)
            scripts.extend(found_scripts)
            print(f"{page_url}: {len(html)} bytes, {len(found_scripts)} scripts")

        scripts = list(dict.fromkeys(scripts))
        print(f"unique bundles to scan: {len(scripts)}")

        for url in scripts:
            try:
                response = client.get(url)
            except Exception:
                continue
            text = response.text
            for match in PAIR_A.finditer(text):
                found.setdefault(match.group(1), match.group(2))
            for match in PAIR_B.finditer(text):
                found.setdefault(match.group(2), match.group(1))
            if all(target in found for target in TARGETS):
                break

    print(f"\noperations with a hash: {len(found)}")
    for name, sha in sorted(found.items()):
        marker = " <== needed" if name in TARGETS else ""
        print(f"  {name:45} {sha[:16]}...{marker}")

    out = Path(__file__).resolve().parent.parent / ".spike" / "hashes-http.json"
    out.parent.mkdir(exist_ok=True)
    import json

    out.write_text(json.dumps(found, indent=2), encoding="utf-8")
    missing = [target for target in TARGETS if target not in found]
    print(f"\nmissing: {missing or 'none'}")
    print(f"saved: {out}")
    return 0 if not missing else 2


if __name__ == "__main__":
    raise SystemExit(main())
