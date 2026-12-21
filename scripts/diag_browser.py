"""Diagnose which browser launch path works on this machine.

Run: .venv\\Scripts\\python.exe scripts\\diag_browser.py
"""

from __future__ import annotations

import contextlib
import io
import shutil
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright


def try_launch(label: str, **kwargs) -> None:
    profile = Path(tempfile.mkdtemp()) / "p"
    profile.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=str(profile), args=["--mute-audio"], no_viewport=True, **kwargs
            )
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ua = page.evaluate("navigator.userAgent")
            print(f"[OK]   {label}: {ua[:80]}")
            ctx.close()
    except Exception as exc:  # noqa: BLE001
        message = str(exc).strip().splitlines()
        first = message[0] if message else type(exc).__name__
        print(f"[FAIL] {label}: {first[:200]}")
    finally:
        shutil.rmtree(profile.parent, ignore_errors=True)


def main() -> int:
    chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    print(f"chrome exists: {Path(chrome).exists()}   edge exists: {Path(edge).exists()}")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try_launch("channel=chrome headless", channel="chrome", headless=True)
        try_launch("channel=chrome headful", channel="chrome", headless=False)
        try_launch("executable_path=chrome headless", executable_path=chrome, headless=True)
        try_launch("channel=msedge headless", channel="msedge", headless=True)
        try_launch("bundled chromium headless", headless=True)
    print(buf.getvalue())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
