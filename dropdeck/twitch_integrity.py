"""Mint a fresh Twitch Client-Integrity token using a plain, off-screen Chrome.

Twitch's GQL account queries (dropCampaigns / Inventory) return IntegrityCheckFailed
without a Client-Integrity token that Twitch's own Kasada SDK minted for this account and
device id. TwitchDropsMiner does the same thing (src/auth/browser_login.py): load only
Twitch's bot-check SDK into https://www.twitch.tv/robots.txt and call /integrity.

This is a different page from the login window: Twitch does not flag CDP here, and
headless is rejected by Kasada, so the window is an ordinary Chrome placed off-screen.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import time
import uuid
from typing import Any

from . import paths
from .auth import _chrome_candidates
from .cdp import CDP, free_port, wait_for_cdp

INTEGRITY_SDK_PAGE = "https://www.twitch.tv/robots.txt"
INTEGRITY_SDK_URL = (
    "https://k.twitchcdn.net/149e9513-01fa-4fb0-aad4-566afd725d1b/"
    "2d206a39-8ed7-437e-a3be-862e0f06eea3/p.js"
)
DEFAULT_TTL_S = 4 * 3600
RENEW_MARGIN_S = 15 * 60
MINT_TIMEOUT_S = 120


def decode_integrity_expiry(token: str) -> float | None:
    """Expiry (epoch seconds) from the token's JWT exp claim, if decodable."""
    try:
        payload_b64 = token.split(".")[1]
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        exp = payload.get("exp")
        if isinstance(exp, (int, float)):
            return float(exp)
    except Exception:
        pass
    return None


def _mint_js(headers: dict[str, str], sdk_url: str, timeout_ms: int) -> str:
    return (
        "(async () => {\n"
        f"  const headers = {json.dumps(headers)};\n"
        f"  const sdk = {json.dumps(sdk_url)};\n"
        "  return await new Promise(resolve => {\n"
        f"    const deadline = setTimeout(() => resolve({{failure: 'sdk_timeout'}}), {timeout_ms});\n"
        "    const finish = value => { clearTimeout(deadline); resolve(value); };\n"
        "    document.addEventListener('kpsdk-load', () => {\n"
        "      try { window.KPSDK.configure([{protocol: 'https:', method: 'POST', "
        "domain: 'gql.twitch.tv', path: '/integrity'}]); } catch (e) {}\n"
        "    }, {once: true});\n"
        "    document.addEventListener('kpsdk-ready', async () => {\n"
        "      try {\n"
        "        const r = await window.fetch('https://gql.twitch.tv/integrity', "
        "{method: 'POST', headers, body: null, credentials: 'omit', mode: 'cors'});\n"
        "        finish({status: r.status, data: await r.json()});\n"
        "      } catch (e) { finish({failure: 'integrity_fetch'}); }\n"
        "    }, {once: true});\n"
        "    const script = document.createElement('script');\n"
        "    script.onerror = () => finish({failure: 'sdk_script'});\n"
        "    script.src = sdk;\n"
        "    document.body.appendChild(script);\n"
        "  });\n"
        "})()"
    )


def mint_integrity_token(auth_token: str, device_id: str, client_id: str,
                         timeout_s: int = MINT_TIMEOUT_S) -> tuple[str, float] | None:
    """Return (token, expires_at_epoch_s) or None on any failure."""
    if not auth_token:
        return None
    chrome = next(iter(_chrome_candidates()), None)
    if not chrome:
        return None
    profile = paths.BROWSER_DIR / f"integrity-{uuid.uuid4().hex[:8]}"
    profile.mkdir(parents=True, exist_ok=True)
    port = free_port()
    proc = subprocess.Popen(
        [
            chrome,
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            f"--remote-allow-origins=http://127.0.0.1:{port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate",
            "--disable-blink-features=AutomationControlled",
            "--window-position=-32000,-32000",
            "--window-size=480,360",
            "--mute-audio",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    cdp: CDP | None = None
    try:
        ws = wait_for_cdp(f"http://127.0.0.1:{port}")
        cdp = CDP(ws)
        targets = cdp.call("Target.getTargets").get("targetInfos", [])
        page = next((t for t in targets if t.get("type") == "page"), None)
        if not page:
            return None
        session = cdp.call("Target.attachToTarget",
                           {"targetId": page["targetId"], "flatten": True}).get("sessionId")
        if not session:
            return None
        cdp.call("Page.enable", session_id=session)
        cdp.call("Page.navigate", {"url": INTEGRITY_SDK_PAGE}, session_id=session, timeout=30.0)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                state = cdp.call("Runtime.evaluate", {"expression": "document.readyState",
                                                      "returnByValue": True},
                                 session_id=session, timeout=5.0)
                if (state.get("result") or {}).get("value") == "complete":
                    break
            except Exception:
                pass
            time.sleep(0.4)

        headers: dict[str, str] = {
            "authorization": f"OAuth {auth_token}",
            "client-id": client_id,
        }
        if device_id:
            headers["x-device-id"] = device_id
        js = _mint_js(headers, INTEGRITY_SDK_URL, timeout_s * 1000)
        reply = cdp.call(
            "Runtime.evaluate",
            {"expression": js, "awaitPromise": True, "returnByValue": True},
            session_id=session, timeout=timeout_s + 15,
        )
        value: Any = (reply.get("result") or {}).get("value") or {}
        data = value.get("data") or {}
        token = data.get("token")
        if value.get("status") != 200 or not token:
            return None
        expiration = data.get("expiration")
        if isinstance(expiration, (int, float)):
            expires_at = float(expiration) / 1000.0
        else:
            expires_at = decode_integrity_expiry(token) or (time.time() + DEFAULT_TTL_S)
        return str(token), expires_at
    except Exception:
        return None
    finally:
        if cdp is not None:
            try:
                cdp.call("Browser.close", timeout=5.0)
            except Exception:
                pass
            cdp.close()
        try:
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        shutil.rmtree(profile, ignore_errors=True)
