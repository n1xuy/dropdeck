"""Import a session from an existing Chromium/WebView2 profile (DPAPI-encrypted cookies).

This is the "use the browser I already have" path: no window, no sign-in, no Playwright.
Chrome's own profile is off-limits (App-Bound Encryption), but WebView2 profiles such as the one
the old collector uses are plain DPAPI and can be read by the same Windows user.

  python scripts/import_profile.py list                       # show candidate profiles
  python scripts/import_profile.py inspect <profile-dir>      # cookie names per domain
  python scripts/import_profile.py import <profile-dir> kick  # write %APPDATA%\\dropdeck\\sessions\\kick.json

Values are never printed; only names and lengths.
"""

from __future__ import annotations

import base64
import ctypes
import json
import shutil
import sqlite3
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.models import Platform

CANDIDATES = [
    Path.home() / "AppData/Roaming/Stream Drop Collector/Accounts",
    Path.home() / "AppData/Roaming/Stream Drop Collector/Stream Drop Collector.exe.WebView2/EBWebView",
    Path.home() / "AppData/Local/Microsoft/Edge/User Data",
]


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi_decrypt(data: bytes) -> bytes:
    buffer_in = DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_char)))
    buffer_out = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(buffer_in), None, None, None, None, 0x1, ctypes.byref(buffer_out)
    ):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(buffer_out.pbData, buffer_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(buffer_out.pbData)


def aes_key(profile: Path) -> bytes:
    state = json.loads((profile / "Local State").read_text(encoding="utf-8", errors="replace"))
    crypt = state.get("os_crypt") or {}
    if "app_bound_encrypted_key" in crypt:
        raise SystemExit("this profile uses App-Bound Encryption - cookies cannot be read from outside")
    blob = base64.b64decode(crypt["encrypted_key"])
    if not blob.startswith(b"DPAPI"):
        raise SystemExit("unexpected encrypted_key format")
    return dpapi_decrypt(blob[5:])


def decrypt_value(key: bytes, blob: bytes) -> str:
    if not blob:
        return ""
    prefix = blob[:3]
    if prefix in (b"v10", b"v11"):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        nonce, payload = blob[3:15], blob[15:]
        return AESGCM(key).decrypt(nonce, payload, None).decode("utf-8", "replace")
    if prefix == b"v20":
        raise SystemExit("cookie is App-Bound (v20) - not readable outside Chrome")
    return blob.decode("utf-8", "replace")


def cookie_rows(profile: Path) -> tuple[list[tuple[str, str, str, bytes]], bytes]:
    db = profile / "Default" / "Network" / "Cookies"
    if not db.exists():
        db = profile / "Default" / "Cookies"
    if not db.exists():
        raise SystemExit(f"no Cookies database under {profile}")
    key = aes_key(profile)
    tmp = Path(tempfile.mkdtemp()) / "Cookies"
    shutil.copy2(db, tmp)
    conn = sqlite3.connect(str(tmp))
    rows = conn.execute(
        "SELECT host_key, name, path, encrypted_value, value FROM cookies"
    ).fetchall()
    conn.close()
    shutil.rmtree(tmp.parent, ignore_errors=True)
    out = []
    for host, name, path, enc, plain in rows:
        value = decrypt_value(key, enc) if enc else (plain or "")
        out.append((host, name, path, value))
    return out, key


def cmd_list() -> int:
    print("candidate profiles:")
    for base in CANDIDATES:
        if not base.exists():
            continue
        if (base / "Local State").exists():
            print(f"  {base}")
        for child in base.iterdir():
            if child.is_dir() and (child / "Local State").exists():
                print(f"  {child}")
    return 0


def cmd_inspect(profile: Path) -> int:
    rows, _ = cookie_rows(profile)
    hits = [(h, n, v) for h, n, _p, v in rows if "kick" in h or "twitch" in h]
    if not hits:
        print("no kick/twitch cookies in this profile")
        return 0
    current = None
    for host, name, value in sorted(hits):
        if host != current:
            print(f"\n{host}")
            current = host
        print(f"   {name:28} {'len=' + str(len(value)) if value else 'EMPTY/undecryptable'}")
    return 0


def cmd_import(profile: Path, platform: Platform) -> int:
    from dropdeck.auth import save_session
    from dropdeck.store import Store

    rows, _ = cookie_rows(profile)
    match = "kick.com" if platform is Platform.KICK else "twitch.tv"
    cookies = []
    for host, name, path, value in rows:
        if match not in host or not value:
            continue
        cookies.append({
            "name": name, "value": value, "domain": host, "path": path or "/",
            "expires": -1, "httpOnly": False, "secure": True, "sameSite": "Lax",
        })
    if not cookies:
        print(f"no usable {match} cookies found")
        return 1
    needles = ("auth-token", "session_token", "kick_session", "XSRF-TOKEN")
    found = sorted({c["name"] for c in cookies if c["name"] in needles})
    print(f"importing {len(cookies)} cookies for {match}; session cookies present: {found}")
    path = save_session(platform, {
        "cookies": cookies,
        "source": str(profile),
        "imported": True,
    })
    store = Store()
    store.upsert_account(platform, None, str(path))
    store.decide(platform, "auth_import", {"source": str(profile), "cookies": len(cookies)})
    store.close()
    print(f"saved: {path}")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] == "list":
        return cmd_list()
    if sys.argv[1] == "inspect":
        return cmd_inspect(Path(sys.argv[2]))
    if sys.argv[1] == "import":
        platform = Platform.KICK if sys.argv[3].lower() == "kick" else Platform.TWITCH
        return cmd_import(Path(sys.argv[2]), platform)
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
