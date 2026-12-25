"""Offline self-test: one-click local backup and restore, including path safety.

Run: .venv\\Scripts\\python.exe scripts\\selftest_backup.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import actions, backup, paths
from dropdeck.config import Config
from dropdeck.models import Platform
from dropdeck.store import Store


def test_backup_and_restore_round_trip():
    cfg = Config.load()
    cfg.data["watchlist"] = ["Rustmas 2026"]
    cfg.data["guard"]["daily_minutes_limit"] = 123
    cfg.save()
    store = Store()
    store.decide(Platform.KICK, "claim_ok", {"reward": "Sleigh"})
    session = paths.SESSION_DIR / "kick.json"
    session.write_text('{"cookies": []}', encoding="utf-8")

    archive = backup.create("unit")
    assert archive.is_file() and archive.name in [b["name"] for b in backup.list_backups()]
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        assert "config.yaml" in names and "dropdeck.db" in names and "sessions/kick.json" in names

    # Change everything, then restore
    cfg.data["watchlist"] = []
    cfg.data["guard"]["daily_minutes_limit"] = 0
    cfg.save()
    store.decide(Platform.KICK, "claim_failed", {"why": "changed"})
    session.write_text("{}", encoding="utf-8")

    out = actions.run_action(store, cfg, {"action": "restore", "name": archive.name})
    assert "restored" in out.lower(), out
    assert cfg.watchlist == ["Rustmas 2026"]
    assert cfg.guard["daily_minutes_limit"] == 123
    assert session.read_text(encoding="utf-8") == '{"cookies": []}'
    # DB connection still usable after reopen
    assert any(r["kind"] == "claim_ok" for r in store.decisions(50))
    store.close()
    print("  ok  test_backup_and_restore_round_trip")


def test_restore_refuses_bad_archives():
    good = backup.create("safety")
    bad = paths.HOME / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../outside.txt", "evil")
    try:
        backup.restore(bad)
        raise AssertionError("path traversal must be refused")
    except ValueError:
        pass
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("readme.txt", "not a backup")
    try:
        backup.restore(bad)
        raise AssertionError("unrelated zip must be refused")
    except ValueError:
        pass
    try:
        backup.restore(paths.HOME / "missing.zip")
        raise AssertionError("missing file must be refused")
    except ValueError:
        pass
    assert good.is_file()
    print("  ok  test_restore_refuses_bad_archives")


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("\nALL BACKUP TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
