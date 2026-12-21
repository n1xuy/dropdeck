"""Inspect the raw cookie blob layout in the Edge profile (prefixes, key length).

Run: .venv\\Scripts\\python.exe scripts/diag_cookie_bytes.py
"""

from __future__ import annotations

import base64
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.profile_import import candidate_profiles

PROFILE = Path.home() / "AppData/Roaming/dropdeck/browser/edge-kick"


def main() -> int:
    print(f"profile: {PROFILE}")
    state = json.loads((PROFILE / "Local State").read_text(encoding="utf-8", errors="replace"))
    crypt = state.get("os_crypt") or {}
    print(f"os_crypt keys: {sorted(crypt.keys())}")
    key_blob = base64.b64decode(crypt["encrypted_key"])
    print(f"encrypted_key prefix: {key_blob[:5]!r} total_len={len(key_blob)}")

    db = PROFILE / "Default" / "Network" / "Cookies"
    tmp = Path(tempfile.mkdtemp()) / "Cookies"
    shutil.copy2(db, tmp)
    conn = sqlite3.connect(str(tmp))
    rows = conn.execute(
        "SELECT host_key, name, length(encrypted_value), encrypted_value, length(value), value "
        "FROM cookies ORDER BY host_key, name LIMIT 8"
    ).fetchall()
    conn.close()
    shutil.rmtree(tmp.parent, ignore_errors=True)

    for host, name, enc_len, enc, plain_len, plain in rows:
        head = bytes(enc[:8]) if enc else b""
        print(f"  {host[:30]:30} {name[:24]:24} enc_len={enc_len:5} "
              f"head={head!r:20} hex={head.hex()[:20]} plain_len={plain_len}")

    print("\ndistinct prefixes:")
    conn = sqlite3.connect(str(db))
    all_rows = conn.execute("SELECT encrypted_value, value FROM cookies").fetchall()
    conn.close()
    prefixes: dict[bytes, int] = {}
    empties = 0
    for enc, plain in all_rows:
        if not enc:
            empties += 1
            continue
        prefixes[bytes(enc[:3])] = prefixes.get(bytes(enc[:3]), 0) + 1
    for prefix, count in prefixes.items():
        print(f"  {prefix!r}: {count}")
    print(f"  (no encrypted_value at all: {empties})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
