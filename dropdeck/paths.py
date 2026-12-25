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


def secure_file(path: Path) -> None:
    """Restrict a file to the current Windows user (no inherited access)."""
    if os.name != "nt":  # pragma: no cover - platform specific
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return
    try:
        import subprocess
        user = subprocess.check_output(["whoami"], text=True).strip()
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    except Exception:
        pass
