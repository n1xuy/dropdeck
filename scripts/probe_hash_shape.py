"""Why did the HTTP hash scan find nothing? Look at how the bundles actually carry hashes.

Run: .venv\\Scripts\\python.exe scripts/probe_hash_shape.py
"""

from __future__ import annotations

import re
import sys

import httpx

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
}


def main() -> int:
    with httpx.Client(timeout=45.0, headers=HEADERS, follow_redirects=True) as client:
        html = client.get("https://www.twitch.tv/drops/campaigns").text
        scripts = list(dict.fromkeys(re.findall(r'src="(https://[^"]+?\.js)"', html)))
        print(f"{len(scripts)} bundles")
        total_hashes = 0
        for url in scripts:
            try:
                text = client.get(url).text
            except Exception:
                continue
            hashes = re.findall(r"sha256Hash", text)
            ops = re.findall(r"ViewerDropsDashboard|DropCampaignDetails|DropsPage_Claim", text)
            if hashes or ops:
                total_hashes += len(hashes)
                print(f"  {url.split('/')[-1][:60]:60} sha256Hash x{len(hashes):<3} ops={sorted(set(ops))}")
                if hashes:
                    index = text.find("sha256Hash")
                    print(f"      context: ...{text[max(0, index - 160):index + 100]}...")
        print(f"\ntotal sha256Hash occurrences across bundles: {total_hashes}")
        if not total_hashes:
            print("=> hashes are not shipped in the static bundles; they are fetched or built at runtime")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
