"""Why did the Kick request blow up on header encoding? Inspect the imported cookies.

Prints names, ASCII-safety and lengths only — never values.

Run: .venv\\Scripts\\python.exe scripts/diag_kick_cookies.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.auth import load_session
from dropdeck.models import Platform


def ascii_safe(text: str) -> bool:
    try:
        text.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def main() -> int:
    session = load_session(Platform.KICK)
    if not session:
        print("no kick session")
        return 1

    print(f"cookies: {len(session.get('cookies') or [])}")
    for cookie in session.get("cookies") or []:
        name = str(cookie.get("name"))
        value = str(cookie.get("value") or "")
        flag = "ok" if ascii_safe(value) else "NON-ASCII"
        bad = ""
        if not ascii_safe(value):
            bad = " chars=" + ",".join(f"U+{ord(c):04X}" for c in value
                                       if ord(c) > 127)[:120]
        print(f"  {name:28} domain={cookie.get('domain'):22} len={len(value):4} {flag}{bad}")

    user_agent = str(session.get("user_agent") or "")
    print(f"\nuser_agent ascii-safe: {ascii_safe(user_agent)} len={len(user_agent)}")

    xsrf = next((c["value"] for c in session.get("cookies") or [] if c["name"] == "XSRF-TOKEN"), None)
    if xsrf:
        from urllib.parse import unquote

        decoded = unquote(str(xsrf))
        print(f"XSRF cookie      ascii-safe: {ascii_safe(str(xsrf))}")
        print(f"XSRF url-decoded ascii-safe: {ascii_safe(decoded)} "
              f"len={len(decoded)}")
        print(f"XSRF decoded looks like JSON: {decoded.lstrip().startswith('{')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
