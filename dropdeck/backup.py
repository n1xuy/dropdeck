"""One-click local backup and restore of everything DropDeck owns.

Sessions contain live platform cookies: the archive is written with 0o600-equivalent
NTFS permissions for the current user only, and restore refuses paths outside DropDeck's
home. Nothing leaves this computer.
"""

from __future__ import annotations

import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from . import paths

BACKUP_DIR_NAME = "backups"
MAX_ARCHIVE_MB = 128


def _backup_home() -> Path:
    return paths.HOME / BACKUP_DIR_NAME


def _secure(path: Path) -> None:
    """Restrict an archive to the current Windows user (no inherited access)."""
    if os.name != "nt":  # pragma: no cover - platform specific
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return
    try:
        import subprocess
        user = subprocess.check_output(["whoami"], text=True).strip()
        # /inheritance:r removes inherited ACEs; :F grants full control to this user only.
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
    except Exception:
        pass


def _members() -> list[tuple[Path, str]]:
    """Files to include, as (absolute path, relative name inside the zip)."""
    items: list[tuple[Path, str]] = []
    config = paths.CONFIG_PATH
    if config.is_file():
        items.append((config, "config.yaml"))
    if paths.SESSION_DIR.is_dir():
        for path in sorted(paths.SESSION_DIR.glob("*.json")):
            items.append((path, f"sessions/{path.name}"))
    return items


def create(name: str | None = None) -> Path:
    """Write a timestamped zip under <home>/backups and return its path.

    Uses SQLite's online backup API so a live WAL database is captured consistently
    without copying -wal/-shm sidecars.
    """
    import sqlite3
    import tempfile

    paths.ensure_dirs()
    out_dir = _backup_home()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = "".join(ch for ch in str(name or "") if ch.isalnum() or ch in "-_")[:40]
    filename = f"dropdeck-{stamp}{'-' + safe if safe else ''}.zip"
    target = out_dir / filename
    tmp = target.with_suffix(".tmp")
    with tempfile.TemporaryDirectory() as tmp_str:
        snapshot_db = Path(tmp_str) / "dropdeck.db"
        if paths.DB_PATH.is_file():
            src = sqlite3.connect(str(paths.DB_PATH))
            dst = sqlite3.connect(str(snapshot_db))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path, rel in _members():
                archive.write(path, rel)
            if snapshot_db.is_file():
                archive.write(snapshot_db, "dropdeck.db")
    if tmp.stat().st_size > MAX_ARCHIVE_MB * 1024 * 1024:
        tmp.unlink(missing_ok=True)
        raise ValueError("backup is unexpectedly large - aborted")
    os.replace(tmp, target)
    _secure(target)
    return target


def list_backups() -> list[dict[str, object]]:
    folder = _backup_home()
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("dropdeck-*.zip"), reverse=True):
        out.append({"name": path.name, "size_kb": round(path.stat().st_size / 1024)})
    return out[:20]


def _safe_member(name: str) -> bool:
    if name.startswith("/") or "\\" in name or ".." in Path(name).parts:
        return False
    return name in ("config.yaml", "dropdeck.db", "dropdeck.db-wal", "dropdeck.db-shm") \
        or (name.startswith("sessions/") and name.endswith(".json") and "/" not in name[9:])


def restore(path: str | Path) -> str:
    """Restore config, database and sessions from a DropDeck backup zip."""
    source = Path(path)
    if not source.is_file():
        raise ValueError("backup file does not exist")
    if source.stat().st_size > MAX_ARCHIVE_MB * 1024 * 1024:
        raise ValueError("backup file is unexpectedly large - aborted")
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
        if not names or not any(n in ("config.yaml", "dropdeck.db") for n in names):
            raise ValueError("not a DropDeck backup (no config.yaml or dropdeck.db)")
        bad = [n for n in names if not _safe_member(n)]
        if bad:
            raise ValueError("backup contains unexpected paths - refused")
        # Stage first so a corrupt zip never leaves a half-restored home.
        stage = paths.HOME / ".restore-stage"
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True, exist_ok=True)
        try:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                target = stage / info.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            paths.ensure_dirs()
            for name in ("config.yaml", "dropdeck.db"):
                staged = stage / name
                if staged.is_file():
                    if name == "dropdeck.db":
                        # A WAL from the old database must never replay onto the restored one.
                        for suffix in ("-wal", "-shm"):
                            (paths.HOME / (name + suffix)).unlink(missing_ok=True)
                    os.replace(staged, paths.HOME / name)
            for staged in sorted((stage / "sessions").glob("*.json")) if (stage / "sessions").is_dir() else []:
                os.replace(staged, paths.SESSION_DIR / staged.name)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    return f"restored {source.name}; restart DropDeck to apply"
