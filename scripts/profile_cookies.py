"""List cookie NAMES (never values) present in a Chrome profile, to see if a session already exists.

Run: .venv\\Scripts\\python.exe scripts\\profile_cookies.py ["C:\\path\\to\\User Data"]
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

DEFAULT_PROFILE = Path.home() / "AppData/Local/Google/Chrome/User Data"


def main() -> int:
    profile = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PROFILE
    cookie_db = profile / "Default" / "Network" / "Cookies"
    if not cookie_db.exists():
        cookie_db = profile / "Default" / "Cookies"
    if not cookie_db.exists():
        print(f"no Cookies database under {profile}")
        return 1

    tmp = Path(tempfile.mkdtemp()) / "Cookies"
    shutil.copy2(cookie_db, tmp)
    conn = sqlite3.connect(str(tmp))
    rows = conn.execute(
        "SELECT host_key, name FROM cookies WHERE host_key LIKE '%twitch%' OR host_key LIKE '%kick%' "
        "ORDER BY host_key, name"
    ).fetchall()
    conn.close()
    shutil.rmtree(tmp.parent, ignore_errors=True)

    if not rows:
        print(f"no twitch/kick cookies in {cookie_db}")
        return 0

    current = None
    for host, name in rows:
        if host != current:
            print(f"\n{host}")
            current = host
        print(f"   {name}")

    names = {name for _host, name in rows}
    print("\n--- verdict ---")
    print(f"twitch auth-token present : {'auth-token' in names}")
    print("kick session cookie names : "
          + ", ".join(sorted(n for n in names if "session" in n.lower() or "xsrf" in n.lower())) or "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
