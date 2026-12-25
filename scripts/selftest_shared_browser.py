"""Offline self-test: one Chrome, two tabs, both playing at once, low process count.

Uses a local canvas-driven <video> page so no login or network is needed.

Run: .venv\\Scripts\\python.exe scripts\\selftest_shared_browser.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck.models import Platform
from dropdeck.shared_browser import SharedBrowser, SharedTabEngine

PAGE = """<!doctype html><meta charset="utf-8"><video id="v" muted autoplay playsinline></video>
<script>
const c = document.createElement('canvas'); c.width = 160; c.height = 90;
const ctx = c.getContext('2d'); let n = 0;
setInterval(() => { n++; ctx.fillStyle = '#123456'; ctx.fillRect(0,0,160,90);
  ctx.fillStyle = '#fff'; ctx.fillText('frame ' + n, 8, 20); }, 100);
const v = document.getElementById('v');
v.srcObject = c.captureStream(10);
v.play().catch(() => {});
</script>"""


def wait_healthy(browser: SharedBrowser, platform: Platform, seconds: float = 25.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if browser.healthy(platform):
            return True
        time.sleep(0.5)
    return False


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    page = tmp / "watch.html"
    page.write_text(PAGE, encoding="utf-8")
    url = page.as_uri()
    SharedBrowser.reset_instance()
    browser = SharedBrowser.instance()
    try:
        twitch = SharedTabEngine()
        kick = SharedTabEngine()
        twitch.start(Platform.TWITCH, "test-twitch", url=url)
        pid = browser._proc.pid if browser._proc else None
        kick.start(Platform.KICK, "test-kick", url=url)
        assert browser._proc and browser._proc.pid == pid, "second tab must reuse the same Chrome"
        assert wait_healthy(browser, Platform.TWITCH), "Twitch tab never started playing"
        assert wait_healthy(browser, Platform.KICK), "Kick tab never started playing"
        stats = browser.stats()
        print("two tabs:", stats, "chrome pid:", pid)
        assert stats["tabs"] == 2
        assert stats["processes"] > 0 and stats["mib"] > 0

        browser.reload_tab(Platform.TWITCH)
        assert wait_healthy(browser, Platform.TWITCH), "Twitch tab did not recover after reload"
        assert browser.healthy(Platform.KICK), "reloading Twitch must not stop Kick"

        twitch.stop()
        assert wait_healthy(browser, Platform.KICK), "closing Twitch must not stop Kick"
        assert browser._proc and browser._proc.pid == pid, "Chrome must stay alive for Kick"
        print("after closing Twitch:", browser.stats())

        kick.stop()
        assert browser._proc is None, "last tab close must shut Chrome down"
        print("all tabs closed, Chrome stopped")
    finally:
        SharedBrowser.reset_instance()
    print("\nALL SHARED BROWSER TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
