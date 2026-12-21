"""Import a session from a Chromium/WebView2 profile on this machine — no browser, no Playwright.

Chrome's own profile is off-limits (App-Bound Encryption, plus Chrome refuses to launch or expose
devtools on the live profile). WebView2 profiles, such as the ones a WebView2-based app keeps under
its own folder, use plain DPAPI and can be read by the same Windows user.

Three steps, all local: DPAPI-unwrap the AES key from `Local State`, AES-GCM decrypt each cookie,
write a normal DropDeck session file.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import shutil
import sqlite3
import tempfile
from ctypes import wintypes
from pathlib import Path

from .auth import save_session
from .models import Platform
from .store import Store


class ProfileLocked(RuntimeError):
    """The profile is in use by a running browser/app."""


def candidate_profiles() -> list[Path]:
    home = Path.home()
    roots = [
        home / "AppData/Roaming/Stream Drop Collector/Accounts",
        home / "AppData/Roaming/Stream Drop Collector",
        home / "AppData/Local/Microsoft/Edge/User Data",
        home / "AppData/Local/BraveSoftware/Brave-Browser/User Data",
    ]
    found: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        if (root / "Local State").exists():
            found.append(root)
        if root.is_dir():
            for child in root.iterdir():
                if child.is_dir() and (child / "Local State").exists():
                    found.append(child)
                for grandchild in child.glob("*/Local State") if child.is_dir() else []:
                    found.append(grandchild.parent)
    return list(dict.fromkeys(found))


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_decrypt(data: bytes) -> bytes:
    buffer_in = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data),
                                             ctypes.POINTER(ctypes.c_char)))
    buffer_out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(buffer_in), None, None, None, None, 0x1, ctypes.byref(buffer_out)
    ):
        raise ProfileLocked("CryptUnprotectData failed")
    try:
        return ctypes.string_at(buffer_out.pbData, buffer_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(buffer_out.pbData)


def _aes_key(profile: Path) -> bytes:
    state = json.loads((profile / "Local State").read_text(encoding="utf-8", errors="replace"))
    crypt = state.get("os_crypt") or {}
    if "app_bound_encrypted_key" in crypt:
        raise ValueError("profile uses App-Bound Encryption - cookies cannot leave the owning app")
    blob = base64.b64decode(crypt["encrypted_key"])
    if not blob.startswith(b"DPAPI"):
        raise ValueError("unexpected encrypted_key format")
    return _dpapi_decrypt(blob[5:])


def _decrypt(key: bytes, blob: bytes, host: str = "") -> str:
    if not blob:
        return ""
    prefix = blob[:3]
    if prefix in (b"v10", b"v11"):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        raw = AESGCM(key).decrypt(blob[3:15], blob[15:], None)
        # Chromium >= 130 prefixes the plaintext with sha256(host_key).
        if host and len(raw) >= 32 and raw[:32] == hashlib.sha256(host.encode()).digest():
            raw = raw[32:]
        return raw.decode("utf-8", "replace")
    if prefix == b"v20":
        raise ValueError("cookie is App-Bound (v20) - not readable outside its owner")
    return blob.decode("utf-8", "replace")


def read_cookies(profile: Path) -> list[dict[str, object]]:
    db = profile / "Default" / "Network" / "Cookies"
    if not db.exists():
        db = profile / "Default" / "Cookies"
    if not db.exists():
        raise FileNotFoundError(f"no Cookies database under {profile}")
    key = _aes_key(profile)
    tmp_dir = Path(tempfile.mkdtemp())
    tmp = tmp_dir / "Cookies"
    try:
        shutil.copy2(db, tmp)
    except PermissionError as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise ProfileLocked(
            "the profile is in use by a running app - close it and try again"
        ) from exc
    try:
        conn = sqlite3.connect(str(tmp))
        rows = conn.execute(
            "SELECT host_key, name, path, encrypted_value, value FROM cookies"
        ).fetchall()
        conn.close()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    out: list[dict[str, object]] = []
    for host, name, path, encrypted, plain in rows:
        try:
            value = _decrypt(key, encrypted, host) if encrypted else (plain or "")
        except Exception:
            continue
        if not value:
            continue
        out.append({"host": host, "name": name, "path": path or "/", "value": value})
    return out


def domain_for(platform: Platform) -> str:
    return "kick.com" if platform is Platform.KICK else "twitch.tv"


def session_cookies(profile: Path, platform: Platform) -> list[dict[str, object]]:
    wanted = domain_for(platform)
    cookies = []
    for cookie in read_cookies(profile):
        host = str(cookie["host"])
        if wanted not in host:
            continue
        cookies.append({
            "name": cookie["name"], "value": cookie["value"], "domain": host,
            "path": cookie["path"], "expires": -1, "httpOnly": False,
            "secure": True, "sameSite": "Lax",
        })
    return cookies


MARKERS = {
    Platform.KICK: ("session_token",),
    Platform.TWITCH: ("auth-token",),
}


def looks_authenticated(cookies: list[dict[str, object]], platform: Platform) -> bool:
    names = {str(c["name"]) for c in cookies if c.get("value")}
    return any(marker in names for marker in MARKERS[platform])


def import_session(platform: Platform, profile: Path | None = None) -> tuple[Path, dict[str, object]]:
    """Find a profile with a live session for the platform and store a DropDeck session file."""
    profiles = [profile] if profile else candidate_profiles()
    if not profiles:
        raise FileNotFoundError("no importable profiles found on this machine")

    problems: list[str] = []
    for candidate in profiles:
        try:
            cookies = session_cookies(candidate, platform)
        except ProfileLocked as exc:
            problems.append(f"{candidate}: {exc}")
            continue
        except (FileNotFoundError, ValueError) as exc:
            problems.append(f"{candidate}: {exc}")
            continue
        if not cookies:
            problems.append(f"{candidate}: no {domain_for(platform)} cookies")
            continue
        if not looks_authenticated(cookies, platform):
            problems.append(f"{candidate}: {len(cookies)} cookies but no session marker")
            continue

        path = save_session(platform, {
            "cookies": cookies,
            "source": str(candidate),
            "imported": True,
        })
        store = Store()
        store.upsert_account(platform, None, str(path))
        store.decide(platform, "auth_import",
                     {"source": str(candidate), "cookies": len(cookies)})
        store.close()
        return path, {"source": str(candidate), "cookies": len(cookies)}

    raise ProfileLocked("\n".join(problems) or "no profile produced a usable session")
