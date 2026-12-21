"""Validate: attach to an already-open Chrome window over CDP and read its cookies as text.

No launching, no decryption — the browser hands the cookies over through devtools.

Run: .venv\\Scripts\\python.exe scripts/diag_cdp_cookies.py 9444
"""

from __future__ import annotations

import sys

from playwright.sync_api import sync_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "9444"


def main() -> int:
    endpoint = f"http://127.0.0.1:{PORT}"
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(endpoint)
        print(f"attached: version={browser.version}")
        print(f"contexts: {len(browser.contexts)}")
        context = browser.contexts[0]
        print(f"pages: {[p.url[:60] for p in context.pages]}")
        cookies = context.cookies()
        print(f"cookies visible: {len(cookies)}")
        for cookie in cookies[:12]:
            value = str(cookie["value"])
            printable = value.isprintable() and value.isascii()
            print(f"  {cookie['domain']:22} {cookie['name']:24} len={len(value):4} "
                  f"text={'yes' if printable else 'NO'} httpOnly={cookie['httpOnly']}")
        usable = [c for c in cookies if c["name"] in ("auth-token", "kick_session", "session_token")]
        print(f"\nsession cookies: {[(c['name'], len(str(c['value']))) for c in usable]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
