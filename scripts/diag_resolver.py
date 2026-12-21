"""Verify the browser resolver picks a real browser (headless, no window, no login).

Run: .venv\\Scripts\\python.exe scripts/diag_resolver.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright

from dropdeck.auth import _launch_browser, resolve_profile
from dropdeck.models import Platform


def main() -> int:
    print("chrome candidates:")
    from dropdeck.auth import _chrome_candidates, _edge_candidates

    for path in _chrome_candidates():
        print(f"  chrome: {path}")
    for path in _edge_candidates():
        print(f"  edge  : {path}")

    tmp = Path(tempfile.mkdtemp())
    with sync_playwright() as pw:
        context, strategy = _launch_browser(pw, tmp / "profile", headless=True)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto("https://www.twitch.tv/", wait_until="domcontentloaded", timeout=45_000)
        title = page.title()
        cookies = [c["name"] for c in context.cookies() if "twitch" in (c.get("domain") or "")]
        print(f"\nlaunched with : {strategy}")
        print(f"title         : {title}")
        print(f"twitch cookies: {cookies}")
        context.close()
    shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nresolved default profile: {resolve_profile('default', Platform.TWITCH)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
