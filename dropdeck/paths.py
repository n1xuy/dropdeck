"""Filesystem layout for DropDeck. Everything lives under %APPDATA%\\dropdeck.

Nothing here reads or writes the old C# collector's folders.
"""

from __future__ import annotations

import os
from pathlib import Path


def app_home() -> Path:
    override = os.environ.get("DROPDECK_HOME")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "dropdeck"


HOME = app_home()
DB_PATH = HOME / "dropdeck.db"
CONFIG_PATH = HOME / "config.yaml"
LOG_DIR = HOME / "logs"
SESSION_DIR = HOME / "sessions"
BROWSER_DIR = HOME / "browser"


def ensure_dirs() -> None:
    for path in (HOME, LOG_DIR, SESSION_DIR, BROWSER_DIR):
        path.mkdir(parents=True, exist_ok=True)
