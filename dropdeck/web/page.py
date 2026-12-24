"""Static frontend files served by the dashboard.

The UI lives in dropdeck/web/static/ as plain HTML/CSS/JS - no framework, no build
step, no Python string literals to trip over. This module loads them so the server
and the selftests can read them.
"""

from __future__ import annotations

from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"

PAGE = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
STYLES_CSS = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
APP_JS = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
LOGO_PNG = (STATIC_DIR / "logo.png").read_bytes()
