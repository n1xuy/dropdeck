"""Offline self-test: Chromium v10 cookie decryption must strip Chrome's 32-byte host hash
(sha256(host_key)) that newer Chromium versions prepend to the plaintext.

Run: .venv\\Scripts\\python.exe scripts\\selftest_profile_cookies.py
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from dropdeck.profile_import import _decrypt


def _blob(key: bytes, nonce: bytes, plaintext: bytes) -> bytes:
    return b"v10" + nonce + AESGCM(key).encrypt(nonce, plaintext, None)


def main() -> int:
    key = os.urandom(32)
    nonce = os.urandom(12)
    host = ".kick.com"

    # new Chromium: plaintext = sha256(host) + value
    prefixed = _blob(key, nonce, hashlib.sha256(host.encode()).digest() + b"tok_abc123")
    value = _decrypt(key, prefixed, host)
    print("prefixed cookie ->", repr(value))
    assert value == "tok_abc123", value

    # older Chromium: plaintext = value
    legacy = _blob(key, nonce, b"plain-cookie")
    value = _decrypt(key, legacy, host)
    print("legacy cookie   ->", repr(value))
    assert value == "plain-cookie", value

    print("\nALL PROFILE COOKIE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
