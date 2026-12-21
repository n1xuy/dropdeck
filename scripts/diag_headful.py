"""Can a headful (visible) Chrome window survive from this environment? 25-second probe.

Run: .venv\\Scripts\\python.exe scripts/diag_headful.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright

from dropdeck.auth import _launch_browser


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    with sync_playwright() as pw:
        context, strategy = _launch_browser(pw, tmp / "profile", headless=False)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto("https://www.twitch.tv/login", wait_until="domcontentloaded", timeout=45_000)
        print(f"launched headful with: {strategy}")
        for i in range(5):
            time.sleep(5)
            try:
                alive = page.is_closed() is False
                title = page.title()
                print(f"  t+{(i + 1) * 5:>2}s alive={alive} title={title!r}")
            except Exception as exc:  # noqa: BLE001
                print(f"  t+{(i + 1) * 5:>2}s DIED: {type(exc).__name__}: {exc}")
                break
        try:
            context.close()
        except Exception:
            pass
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
