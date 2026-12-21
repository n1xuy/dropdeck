"""Experiment: can we seed our own profile with the user's real Chrome cookies and read them?

Copies only the files that matter (Local State + Default/Network/Cookies + Preferences) into a
throwaway user-data-dir, launches headless Chrome on it, and reports whether decryptable cookies
for twitch/kick survived the trip.

Run: .venv\\Scripts\\python.exe scripts/diag_profile_import.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright

SOURCE = Path.home() / "AppData/Local/Google/Chrome/User Data"
TARGET = Path(tempfile.mkdtemp()) / "profile"


def copy_essentials(src: Path, dst: Path) -> list[str]:
    dst.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in ("Local State", "First Run"):
        if (src / name).exists():
            shutil.copy2(src / name, dst / name)
            copied.append(name)
    for rel in ("Default/Network/Cookies", "Default/Preferences", "Default/Network/Cookies-journal"):
        source = src / rel
        if not source.exists():
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied.append(rel)
    return copied


def main() -> int:
    if not SOURCE.exists():
        print(f"no such profile: {SOURCE}")
        return 1

    local_state = SOURCE / "Local State"
    if local_state.exists():
        data = json.loads(local_state.read_text(encoding="utf-8", errors="replace"))
        crypt = (data.get("os_crypt") or {})
        print(f"os_crypt keys present: {sorted(crypt.keys())}")
        print(f"app-bound encryption in use: {'app_bound_encrypted_key' in crypt}")

    copied = copy_essentials(SOURCE, TARGET)
    print(f"copied: {copied}")

    with sync_playwright() as pw:
        context, strategy = _launch(pw)
        cookies = context.cookies()
        twitch = [c for c in cookies if "twitch" in (c.get("domain") or "")]
        kick = [c for c in cookies if "kick" in (c.get("domain") or "")]
        print(f"launched with: {strategy}")
        print(f"twitch cookies visible: {[(c['name'], bool(c['value'])) for c in twitch]}")
        print(f"kick cookies visible  : {[(c['name'], bool(c['value'])) for c in kick]}")
        usable = any(c["name"] == "auth-token" and c["value"] for c in twitch)
        print(f"\nVERDICT: default-profile cookie import {'WORKS' if usable else 'does NOT work'}")
        context.close()
    return 0


def _launch(pw):
    chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    try:
        return pw.chromium.launch_persistent_context(
            user_data_dir=str(TARGET), channel="chrome", headless=True,
            args=["--mute-audio", "--no-first-run"], no_viewport=True,
        ), "channel=chrome"
    except Exception:
        return pw.chromium.launch_persistent_context(
            user_data_dir=str(TARGET), executable_path=chrome, headless=True,
            args=["--mute-audio", "--no-first-run"], no_viewport=True,
        ), "chrome.exe"


if __name__ == "__main__":
    raise SystemExit(main())
