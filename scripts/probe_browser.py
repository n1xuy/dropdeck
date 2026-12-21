"""Throwaway probe: can Playwright drive the installed Chrome, and can we capture
Twitch GQL persisted-query hashes from live page traffic?

Run: .venv\\Scripts\\python.exe scripts\\probe_browser.py
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / ".spike"
OUT.mkdir(exist_ok=True)
PROFILE = OUT / "probe-profile"

captured: dict[str, str] = {}


def on_request(request):
    if "gql.twitch.tv" not in request.url:
        return
    body = request.post_data
    if not body:
        return
    try:
        payload = json.loads(body)
    except Exception:
        return
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        op = item.get("operationName")
        sha = (((item.get("extensions") or {}).get("persistedQuery") or {}).get("sha256Hash"))
        if op and sha:
            captured[op] = sha


def main() -> int:
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            channel="chrome",
            headless=True,
            args=["--mute-audio"],
        )
        page = ctx.new_page()
        page.on("request", on_request)
        for url in ("https://www.twitch.tv/drops/campaigns", "https://www.twitch.tv/"):
            print(f"-> {url}")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            except Exception as exc:
                print(f"   navigation warning: {exc}")
            time.sleep(6)
        browser_version = ctx.pages[0].evaluate("navigator.userAgent")
        print(f"user agent: {browser_version[:110]}")
        print(f"gql operations captured: {len(captured)}")
        for op, sha in sorted(captured.items()):
            print(f"  {op:45} {sha[:16]}...")
        (OUT / "hashes-probe.json").write_text(json.dumps(captured, indent=2), encoding="utf-8")
        cookies = ctx.cookies()
        print(f"cookies: {len(cookies)} (domains: {sorted({c['domain'] for c in cookies})[:6]})")
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
