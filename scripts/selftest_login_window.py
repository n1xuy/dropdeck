"""Offline self-test: the plain-Chrome DevTools login helpers (no browser, no network).

Run: .venv\\Scripts\\python.exe scripts\\selftest_login_window.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck import login_window
from dropdeck.clients.twitch import CLAIM_HASH, DEFAULT_HASHES, TwitchClient
from dropdeck.models import Platform


def test_has_session_checks_the_right_marker():
    assert login_window._has_session([{"name": "auth-token", "value": "x"}], Platform.TWITCH)
    assert not login_window._has_session([{"name": "auth-token", "value": ""}], Platform.TWITCH)
    assert login_window._has_session([{"name": "session_token", "value": "y"}], Platform.KICK)
    assert not login_window._has_session([{"name": "auth-token", "value": "x"}], Platform.KICK)


def test_cookie_from_cdp_normalises_fields():
    out = login_window._cookie_from_cdp({
        "name": "auth-token", "value": "tok", "domain": ".twitch.tv", "path": "/",
        "expires": 1234.5, "httpOnly": True, "secure": True, "sameSite": "Lax",
    })
    assert out["name"] == "auth-token" and out["domain"] == ".twitch.tv"
    assert out["expires"] == 1234.5 and out["httpOnly"] is True
    session = login_window._cookie_from_cdp({"name": "s", "value": "v", "domain": "",
                                             "session": True, "expires": 9})
    assert session["expires"] == -1
    assert session["path"] == "/"
    assert session["sameSite"] == "Lax"


def test_capture_gql_request_records_headers_and_hash():
    sink = {"hashes": {}, "headers": {}, "templates": {}}
    login_window.capture_gql_request({
        "url": "https://gql.twitch.tv/gql",
        "headers": {"Client-ID": "abc", "Client-Integrity": "xyz", "Authorization": "OAuth tok"},
        "postData": '[{"operationName": "Inventory", "variables": {"fetchRewardCampaigns": true},'
                    ' "extensions": {"persistedQuery": {"version": 1, "sha256Hash": "deadbeef"}}}]',
    }, sink)
    assert sink["headers"]["client-id"] == "abc"
    assert sink["headers"]["client-integrity"] == "xyz"
    assert sink["headers"]["authorization"] == "OAuth tok"
    assert sink["hashes"]["Inventory"] == "deadbeef"
    assert sink["templates"]["Inventory"]["variables"] == {"fetchRewardCampaigns": True}


def test_capture_gql_request_ignores_other_hosts():
    sink = {"hashes": {}, "headers": {}, "templates": {}}
    login_window.capture_gql_request({"url": "https://www.twitch.tv/", "headers": {"Client-ID": "x"}},
                                     sink)
    assert sink == {"hashes": {}, "headers": {}, "templates": {}}


def test_process_events_reads_requests_and_extra_headers():
    sink = {"hashes": {}, "headers": {}, "templates": {}}
    login_window._process_events([
        {"method": "Network.requestWillBeSent", "params": {"request": {
            "url": "https://gql.twitch.tv/gql", "headers": {"Client-ID": "cid"},
            "postData": '{"operationName": "ViewerDropsDashboard", "extensions": '
                        '{"persistedQuery": {"sha256Hash": "abc"}}}',
        }}},
        {"method": "Network.requestWillBeSentExtraInfo", "params": {
            "headers": {"Client-Integrity": "from-extra", "Other": "ignored"}}},
    ], sink)
    assert sink["hashes"]["ViewerDropsDashboard"] == "abc"
    assert sink["headers"]["client-id"] == "cid"
    assert sink["headers"]["client-integrity"] == "from-extra"
    assert "other" not in sink["headers"]


def test_relevant_filters_by_platform_domain():
    cookies = [
        {"name": "a", "value": "1", "domain": ".twitch.tv"},
        {"name": "b", "value": "2", "domain": ".kick.com"},
        {"name": "c", "value": "3", "domain": "example.com"},
    ]
    assert [c["name"] for c in login_window._relevant(cookies, Platform.TWITCH)] == ["a"]
    assert [c["name"] for c in login_window._relevant(cookies, Platform.KICK)] == ["b"]


def test_twitch_client_falls_back_to_known_hashes():
    session = {
        "cookies": [{"name": "auth-token", "value": "tok", "domain": ".twitch.tv"}],
        "hashes": {},
        "headers": {},
        "templates": {},
    }
    client = TwitchClient(session=session)
    assert client._hash("Inventory") == DEFAULT_HASHES["Inventory"]
    assert client._hash("ViewerDropsDashboard") == DEFAULT_HASHES["ViewerDropsDashboard"]
    assert client._hash("DropCampaignDetails") == DEFAULT_HASHES["DropCampaignDetails"]
    assert client._hash("DropsPage_ClaimDropRewards") == CLAIM_HASH


def test_twitch_client_prefers_captured_hashes():
    session = {
        "cookies": [{"name": "auth-token", "value": "tok", "domain": ".twitch.tv"}],
        "hashes": {"Inventory": "captured123"},
        "headers": {},
        "templates": {},
    }
    assert TwitchClient(session=session)._hash("Inventory") == "captured123"


def test_login_window_does_not_touch_playwright():
    source = Path(login_window.__file__).read_text(encoding="utf-8")
    assert "import playwright" not in source and "playwright.sync_api" not in source, \
        "the login window must not import Playwright"
    assert "Runtime." not in source, "no JS injection on the login page"


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL LOGIN WINDOW TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
