"""Focused test: unwrap the Edge key and decrypt exactly one cookie, reporting every failure.

Run: .venv\\Scripts\\python.exe scripts/diag_decrypt_one.py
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

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROFILE = Path.home() / "AppData/Roaming/dropdeck/browser/edge-kick"


class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi(data: bytes) -> bytes:
    buffer = ctypes.create_string_buffer(data, len(data))  # keep a strong reference
    blob_in = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed err={ctypes.get_last_error()}")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def main() -> int:
    state = json.loads((PROFILE / "Local State").read_text(encoding="utf-8", errors="replace"))
    blob = base64.b64decode(state["os_crypt"]["encrypted_key"])
    raw_key = dpapi(blob[5:])
    print(f"key length: {len(raw_key)} bytes (want 32)")
    print(f"key hex prefix: {raw_key[:8].hex()}")

    db = PROFILE / "Default" / "Network" / "Cookies"
    tmp = Path(tempfile.mkdtemp()) / "Cookies"
    shutil.copy2(db, tmp)
    conn = sqlite3.connect(str(tmp))
    rows = conn.execute(
        "SELECT name, encrypted_value FROM cookies WHERE name IN ('kick_session','cf_clearance') "
        "AND host_key LIKE '%kick.com%'"
    ).fetchall()
    conn.close()
    shutil.rmtree(tmp.parent, ignore_errors=True)

    for name, enc in rows:
        enc = bytes(enc)
        print(f"\n{name}: prefix={enc[:3]!r} total={len(enc)}")
        nonce, payload = enc[3:15], enc[15:]
        print(f"  nonce={nonce.hex()} ct+tag len={len(payload)}")
        try:
            plain = AESGCM(raw_key).decrypt(nonce, payload, None)
            print(f"  DECRYPTED ok, {len(plain)} bytes, printable={plain.isascii()}")
            print(f"  value starts: {plain[:40]!r}")
        except Exception as exc:  # noqa: BLE001
            print(f"  DECRYPT FAILED: {type(exc).__name__}: {exc}")

        # alternative layout: maybe no 12-byte nonce, or a 16-byte nonce
        for skip, label in ((3, "no nonce (v10+ct)"), (19, "16-byte nonce")):
            try:
                plain = AESGCM(raw_key).decrypt(enc[skip:skip + 12] if skip == 19 else enc[3:15],
                                                enc[skip + 12:] if skip == 19 else enc[15:], None)
                print(f"  alt layout {label}: ok {plain[:30]!r}")
            except Exception as exc:  # noqa: BLE001
                print(f"  alt layout {label}: {type(exc).__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
