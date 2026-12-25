"""Offline self-test: Chinese UI, security hardening and settings wiring.

Run: .venv\\Scripts\\python.exe scripts\\selftest_chinese_ui.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import actions
from dropdeck.auth import domain_matches
from dropdeck.models import Platform
from dropdeck.web.page import APP_JS, PAGE, STYLES_CSS


def test_bilingual_ui_defaults_to_english():
    import re
    assert 'lang="en"' in PAGE
    for phrase in ("Mine board", "Inventory", "Accounts",
                   "Activity log", "Check results", "Recent errors", "Settings",
                   "Claim all ready", "Today's summary", "Test notification",
                   "Enable protection", "Daily watch limit", "Claim policy",
                   "Theme", "Language", "Watchlist", "Light mode", "Dark mode"):
        assert phrase in PAGE, f"missing label: {phrase}"
    for removed in ("Why isn't it progressing?", "nav.diagnose", "diagnose.title",
                    "diagnose.lede", "diagnose.browser"):
        assert removed not in PAGE and removed not in APP_JS, f"diagnose leftover: {removed}"
    assert "Settings &amp; backup" not in PAGE
    assert "settings.backupNow" not in PAGE
    assert 'id="backup-list"' not in PAGE
    assert 'data-setting="guard.language"' in PAGE
    assert 'value="en"' in PAGE and 'value="zh"' in PAGE
    assert 'value="light"' in PAGE and 'value="dark"' in PAGE
    for removed in ("twitch_heartbeat", "kick_websocket", "guard.tab_reload_minutes",
                    "guard.memory_limit_mib", "heartbeat_grace_minutes",
                    "heartbeat_fallback_minutes", 'value="browser"'):
        assert removed not in PAGE, f"removed setting still present: {removed}"
    assert 'data-setting="engine"' in PAGE
    assert 'value="auto"' in PAGE and 'value="http"' in PAGE
    assert 'data-i18n=' in PAGE
    for phrase in ("挂机看板", "掉落仓库", "账号登录", "运行日志",
                   "一键领取全部", "今日小结", "测试桌面通知",
                   "免打扰", "每日观看上限", "领取策略", "界面主题", "切换主题",
                   "浅色模式", "深色模式", "关注列表"):
        assert phrase in APP_JS, f"missing zh translation: {phrase}"
    assert 'data-act="unpin"' in APP_JS
    assert 'html[data-theme="light"]' in STYLES_CSS
    assert "function applyTheme(" in APP_JS
    assert "function applyLanguage(" in APP_JS
    assert "const I18N = {" in APP_JS
    for phrase in ("Signed in", "Not signed in", "Paused", "OK", "Chrome"):
        assert phrase.lower() in APP_JS.lower(), f"missing JS text: {phrase}"
    # Every static translation key in the page must exist in both dictionaries.
    keys = set(re.findall(r'data-i18n="([^"]+)"', PAGE))
    keys |= set(re.findall(r'data-i18n-placeholder="([^"]+)"', PAGE))
    keys |= set(re.findall(r'data-i18n-aria-label="([^"]+)"', PAGE))
    for key in sorted(keys):
        count = APP_JS.count(f'"{key}":')
        assert count == 2, f"key {key} must exist in en and zh (found {count})"
    print("  ok  test_bilingual_ui_defaults_to_english")


def test_settings_form_matches_action_schema():
    import re

    keys = set(re.findall(r'data-setting="([^"]+)"', PAGE))
    known = (set(actions.INT_SETTINGS) | set(actions.BOOL_SETTINGS)
             | set(actions.TIME_SETTINGS) | set(actions.CHOICE_SETTINGS) | {"engine"})
    assert keys <= known, f"form sends unknown settings: {keys - known}"
    for required in ("guard.quiet_start", "guard.quiet_end", "guard.daily_minutes_limit",
                     "guard.stop_when_all_claimed", "guard.notifications",
                     "guard.language", "policies.default.claims", "miner.health_tick_s",
                     "ui.theme"):
        assert required in keys, f"form is missing {required}"
    print("  ok  test_settings_form_matches_action_schema")


def test_language_setting_roundtrip():
    from dropdeck.config import Config

    cfg = Config()
    assert cfg.guard.get("language") == "en"
    actions.apply_settings(cfg, {"guard.language": "zh"})
    assert cfg.guard.get("language") == "zh"
    actions.apply_settings(cfg, {"guard.language": "en"})
    assert cfg.guard.get("language") == "en"
    try:
        actions.apply_settings(cfg, {"guard.language": "fr"})
    except ValueError:
        pass
    else:
        raise AssertionError("invalid language should be rejected")
    assert cfg.guard.get("language") == "en"
    print("  ok  test_language_setting_roundtrip")


def test_theme_setting_roundtrip():
    from dropdeck.config import Config

    cfg = Config()
    assert cfg.ui_theme == "light"
    actions.apply_settings(cfg, {"ui.theme": "dark"})
    assert cfg.ui_theme == "dark"
    actions.apply_settings(cfg, {"ui.theme": "light"})
    assert cfg.ui_theme == "light"
    for bad in ("macos", "classic", "neon"):
        try:
            actions.apply_settings(cfg, {"ui.theme": bad})
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid theme {bad} should be rejected")
    assert cfg.ui_theme == "light"
    print("  ok  test_theme_setting_roundtrip")


def test_legacy_theme_values_migrate():
    from dropdeck.config import Config

    assert Config({"ui": {"theme": "macos"}}).ui_theme == "light"
    assert Config({"ui": {"theme": "classic"}}).ui_theme == "dark"
    print("  ok  test_legacy_theme_values_migrate")


def test_cdp_origin_and_cookie_domain_isolation():
    for name in ("login_window.py", "twitch_integrity.py"):
        text = (ROOT / "dropdeck" / name).read_text(encoding="utf-8")
        assert "--remote-allow-origins=*" not in text, f"wildcard CDP origin in {name}"
        assert "--remote-allow-origins=http://127.0.0.1:{port}" in text, f"missing tight origin in {name}"
    assert domain_matches(Platform.TWITCH, ".twitch.tv")
    assert domain_matches(Platform.TWITCH, "gql.twitch.tv")
    assert not domain_matches(Platform.TWITCH, "kick.com")
    assert not domain_matches(Platform.TWITCH, "eviltwitch.tv.attacker.com")
    assert domain_matches(Platform.KICK, "kick.com")
    assert domain_matches(Platform.KICK, ".kick.com")
    assert not domain_matches(Platform.KICK, "twitch.tv")
    print("  ok  test_cdp_origin_and_cookie_domain_isolation")


def test_launcher_and_docs_exist():
    assert (ROOT / "DropDeck.bat").is_file()
    assert not (ROOT / "启动DropDeck.cmd").exists()
    doc = (ROOT / "README_CN.md").read_text(encoding="utf-8")
    for phrase in ("DropDeck.bat", "运行日志", "HttpEngine", "安全说明"):
        assert phrase in doc, f"missing doc section: {phrase}"
    assert STYLES_CSS
    print("  ok  test_launcher_and_docs_exist")


def test_readme_matches_the_current_engine():
    doc = (ROOT / "README.md").read_text(encoding="utf-8")
    for stale in ("headless Chrome player", "engine: browser", "BrowserEngine",
                  "HttpEngine placeholder"):
        assert stale not in doc, f"README still describes removed behaviour: {stale}"
    assert "HttpEngine" in doc


def test_docs_describe_one_click_launcher():
    en = (ROOT / "README.md").read_text(encoding="utf-8")
    zh = (ROOT / "README_CN.md").read_text(encoding="utf-8")
    assert "DropDeck.bat" in en and "double-click" in en.lower()
    assert "DropDeck.bat" in zh and "双击" in zh
    assert "启动DropDeck.cmd" not in en and "启动DropDeck.cmd" not in zh




def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL CHINESE UI TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
