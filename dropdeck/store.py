"""SQLite persistence: campaigns, rewards, channels, scores, sessions, audit trail.

The database is the single source of truth the UI reads from, and it is deliberately
plain SQL so you can open it in any viewer and see exactly what the tool decided.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from . import paths
from .models import Campaign, Channel, Platform, Reward, utcnow

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    platform      TEXT PRIMARY KEY,
    display_name  TEXT,
    session_path  TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    added_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
    platform    TEXT NOT NULL,
    campaign_id TEXT NOT NULL,
    name        TEXT NOT NULL,
    game_name   TEXT,
    game_id     TEXT,
    slug        TEXT,
    starts_at   TEXT,
    ends_at     TEXT,
    status      TEXT NOT NULL DEFAULT 'active',
    updated_at  TEXT NOT NULL,
    connect_url TEXT,
    app_connected INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (platform, campaign_id)
);

CREATE TABLE IF NOT EXISTS rewards (
    platform         TEXT NOT NULL,
    campaign_id      TEXT NOT NULL,
    reward_id        TEXT NOT NULL,
    name             TEXT NOT NULL,
    minutes_required INTEGER NOT NULL DEFAULT 0,
    minutes_mined    INTEGER NOT NULL DEFAULT 0,
    claimed_at       TEXT,
    image_url        TEXT,
    PRIMARY KEY (platform, campaign_id, reward_id)
);

CREATE TABLE IF NOT EXISTS channels (
    platform      TEXT NOT NULL,
    campaign_id   TEXT NOT NULL,
    login         TEXT NOT NULL,
    display_name  TEXT,
    live          INTEGER NOT NULL DEFAULT 0,
    viewers       INTEGER NOT NULL DEFAULT 0,
    category      TEXT,
    eligible      INTEGER NOT NULL DEFAULT 1,
    reject_reason TEXT,
    checked_at    TEXT,
    PRIMARY KEY (platform, campaign_id, login)
);

CREATE TABLE IF NOT EXISTS cooldowns (
    platform  TEXT NOT NULL,
    login     TEXT NOT NULL,
    until_ts  TEXT NOT NULL,
    strikes   INTEGER NOT NULL DEFAULT 1,
    reason    TEXT,
    PRIMARY KEY (platform, login)
);

CREATE TABLE IF NOT EXISTS sessions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    platform      TEXT NOT NULL,
    campaign_id   TEXT NOT NULL,
    channel       TEXT NOT NULL,
    engine        TEXT NOT NULL,
    started_at    TEXT NOT NULL,
    ended_at      TEXT,
    minutes_start INTEGER NOT NULL DEFAULT 0,
    minutes_end   INTEGER,
    end_reason    TEXT
);

CREATE TABLE IF NOT EXISTS decisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    platform    TEXT NOT NULL,
    campaign_id TEXT,
    kind        TEXT NOT NULL,
    detail      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS http_audit (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    platform TEXT NOT NULL,
    method   TEXT NOT NULL,
    url      TEXT NOT NULL,
    status   INTEGER,
    ms       INTEGER,
    note     TEXT
);

CREATE INDEX IF NOT EXISTS idx_decisions_ts ON decisions(ts);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON http_audit(ts);
"""


class Store:
    def __init__(self, path: Path | None = None) -> None:
        paths.ensure_dirs()
        self.path = Path(path or paths.DB_PATH)
        # discovery checks Kick channels in parallel worker threads; those workers only
        # write audit rows, serialised by _audit_lock. Everything else stays on the
        # service thread.
        self._audit_lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self._set_meta("schema_version", str(SCHEMA_VERSION))
        self.conn.commit()

    def _migrate(self) -> None:
        """Add columns introduced after v1 to existing databases without losing data.

        Also runs after reopen(): a restored backup may predate a column, so every
        (re)connection must guarantee the full schema before anyone queries it.
        """
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(campaigns)")}
        for name, decl in (
            ("connect_url", "TEXT"),
            ("app_connected", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if name not in columns:
                self.conn.execute(f"ALTER TABLE campaigns ADD COLUMN {name} {decl}")
        if "account_connected" in columns:
            # Older builds stored the link flag under a different name: carry it over.
            self.conn.execute(
                "UPDATE campaigns SET app_connected = account_connected "
                "WHERE account_connected IS NOT NULL"
            )

    # ---------- plumbing ----------

    def _set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def close(self) -> None:
        self.conn.close()

    def reopen(self) -> None:
        """Reconnect after a restore replaced the database file on disk."""
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    # ---------- accounts ----------

    def upsert_account(self, platform: Platform, display_name: str | None, session_path: str) -> None:
        self.conn.execute(
            "INSERT INTO accounts(platform, display_name, session_path, enabled, added_at) "
            "VALUES(?,?,?,1,?) ON CONFLICT(platform) DO UPDATE SET "
            "display_name=excluded.display_name, session_path=excluded.session_path",
            (platform.value, display_name, session_path, utcnow().isoformat()),
        )
        self.conn.commit()

    def accounts(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM accounts ORDER BY platform"))

    # ---------- campaigns ----------

    def upsert_campaign(self, campaign: Campaign) -> None:
        self.conn.execute(
            "INSERT INTO campaigns(platform, campaign_id, name, game_name, game_id, slug, "
            "starts_at, ends_at, status, updated_at, connect_url, app_connected) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(platform, campaign_id) DO UPDATE SET name=excluded.name, "
            "game_name=excluded.game_name, game_id=excluded.game_id, slug=excluded.slug, "
            "starts_at=excluded.starts_at, ends_at=excluded.ends_at, status=excluded.status, "
            "updated_at=excluded.updated_at, "
            "connect_url=COALESCE(excluded.connect_url, campaigns.connect_url), "
            "app_connected=excluded.app_connected",
            (
                campaign.platform.value,
                campaign.campaign_id,
                campaign.name,
                campaign.game_name,
                campaign.game_id,
                campaign.slug,
                campaign.starts_at,
                campaign.ends_at,
                campaign.status,
                utcnow().isoformat(),
                campaign.connect_url,
                1 if campaign.app_connected else 0,
            ),
        )
        for reward in campaign.rewards:
            self.conn.execute(
                "INSERT INTO rewards(platform, campaign_id, reward_id, name, minutes_required, "
                "minutes_mined, claimed_at, image_url) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(platform, campaign_id, reward_id) DO UPDATE SET "
                "name=excluded.name, minutes_required=excluded.minutes_required, "
                "image_url=excluded.image_url, "
                "minutes_mined=MAX(rewards.minutes_mined, excluded.minutes_mined), "
                "claimed_at=COALESCE(excluded.claimed_at, rewards.claimed_at)",
                (
                    campaign.platform.value,
                    campaign.campaign_id,
                    reward.reward_id,
                    reward.name,
                    reward.minutes_required,
                    reward.minutes_mined,
                    reward.claimed_at,
                    reward.image_url,
                ),
            )
        for channel in campaign.channels:
            self.conn.execute(
                "INSERT INTO channels(platform, campaign_id, login, display_name, live, viewers, "
                "category, eligible, reject_reason, checked_at) VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(platform, campaign_id, login) DO UPDATE SET "
                "display_name=excluded.display_name, live=excluded.live, viewers=excluded.viewers, "
                "category=excluded.category, eligible=excluded.eligible, "
                "reject_reason=excluded.reject_reason, checked_at=excluded.checked_at",
                (
                    campaign.platform.value,
                    campaign.campaign_id,
                    channel.login,
                    channel.display_name,
                    int(channel.live),
                    channel.viewers,
                    channel.category,
                    int(channel.eligible),
                    channel.reject_reason,
                    channel.checked_at or utcnow().isoformat(),
                ),
            )
        self.conn.commit()

    def prune_campaigns(self, platform: Platform, keep_ids: set[str]) -> None:
        """Drop campaigns (and their rewards/channels) that the platform no longer lists."""
        rows = self.conn.execute(
            "SELECT campaign_id FROM campaigns WHERE platform=?", (platform.value,)
        ).fetchall()
        stale = [row["campaign_id"] for row in rows if row["campaign_id"] not in keep_ids]
        for campaign_id in stale:
            for table in ("rewards", "channels"):
                self.conn.execute(
                    f"DELETE FROM {table} WHERE platform=? AND campaign_id=?",
                    (platform.value, campaign_id),
                )
            self.conn.execute(
                "DELETE FROM campaigns WHERE platform=? AND campaign_id=?",
                (platform.value, campaign_id),
            )
        if stale:
            self.conn.commit()

    def campaigns(self, platform: Platform | None = None) -> list[Campaign]:
        sql = "SELECT * FROM campaigns"
        args: tuple[Any, ...] = ()
        if platform:
            sql += " WHERE platform=?"
            args = (platform.value,)
        sql += " ORDER BY ends_at IS NULL, ends_at"
        out: list[Campaign] = []
        for row in self.conn.execute(sql, args):
            platform_value = Platform(row["platform"])
            out.append(
                Campaign(
                    platform=platform_value,
                    campaign_id=row["campaign_id"],
                    name=row["name"],
                    game_name=row["game_name"],
                    game_id=row["game_id"],
                    slug=row["slug"],
                    starts_at=row["starts_at"],
                    ends_at=row["ends_at"],
                    status=row["status"],
                    updated_at=row["updated_at"],
                    connect_url=row["connect_url"],
                    app_connected=bool(row["app_connected"]),
                    rewards=self.rewards(platform_value, row["campaign_id"]),
                    channels=self.channels(platform_value, row["campaign_id"]),
                )
            )
        return out

    def campaign(self, platform: Platform, campaign_id: str) -> Campaign | None:
        for campaign in self.campaigns(platform):
            if campaign.campaign_id == campaign_id:
                return campaign
        return None

    def rewards(self, platform: Platform, campaign_id: str) -> list[Reward]:
        rows = self.conn.execute(
            "SELECT * FROM rewards WHERE platform=? AND campaign_id=? ORDER BY minutes_required",
            (platform.value, campaign_id),
        )
        return [
            Reward(
                reward_id=r["reward_id"],
                name=r["name"],
                minutes_required=r["minutes_required"],
                minutes_mined=r["minutes_mined"],
                claimed_at=r["claimed_at"],
                image_url=r["image_url"],
            )
            for r in rows
        ]

    def channels(self, platform: Platform, campaign_id: str) -> list[Channel]:
        rows = self.conn.execute(
            "SELECT * FROM channels WHERE platform=? AND campaign_id=? ORDER BY eligible DESC, live DESC",
            (platform.value, campaign_id),
        )
        return [
            Channel(
                platform=platform,
                campaign_id=campaign_id,
                login=r["login"],
                display_name=r["display_name"],
                live=bool(r["live"]),
                viewers=r["viewers"],
                category=r["category"],
                eligible=bool(r["eligible"]),
                reject_reason=r["reject_reason"],
                checked_at=r["checked_at"],
            )
            for r in rows
        ]

    def set_channel_eligible(self, platform: Platform, campaign_id: str, login: str,
                             eligible: bool, reason: str | None = None) -> None:
        self.conn.execute(
            "UPDATE channels SET eligible=?, reject_reason=?, checked_at=? "
            "WHERE platform=? AND campaign_id=? AND login=?",
            (int(eligible), reason, utcnow().isoformat(), platform.value, campaign_id, login),
        )
        self.conn.commit()

    def set_channel_live(self, platform: Platform, campaign_id: str, login: str,
                         live: bool, reason: str | None = None) -> None:
        self.conn.execute(
            "UPDATE channels SET live=?, reject_reason=?, checked_at=? "
            "WHERE platform=? AND campaign_id=? AND login=?",
            (int(live), reason, utcnow().isoformat(), platform.value, campaign_id, login),
        )
        self.conn.commit()

    def set_reward_progress(self, platform: Platform, campaign_id: str, reward_id: str, minutes: int) -> None:
        self.conn.execute(
            "UPDATE rewards SET minutes_mined=? WHERE platform=? AND campaign_id=? AND reward_id=?",
            (minutes, platform.value, campaign_id, reward_id),
        )
        self.conn.commit()

    def mark_claimed(self, platform: Platform, campaign_id: str, reward_id: str) -> None:
        self.conn.execute(
            "UPDATE rewards SET claimed_at=? WHERE platform=? AND campaign_id=? AND reward_id=?",
            (utcnow().isoformat(), platform.value, campaign_id, reward_id),
        )
        self.conn.commit()

    # ---------- cooldowns ----------

    def set_cooldown(self, platform: Platform, login: str, minutes: int, reason: str) -> None:
        until = utcnow() + timedelta(minutes=minutes)
        row = self.conn.execute(
            "SELECT strikes FROM cooldowns WHERE platform=? AND login=?", (platform.value, login)
        ).fetchone()
        strikes = (row["strikes"] if row else 0) + 1
        self.conn.execute(
            "INSERT INTO cooldowns(platform, login, until_ts, strikes, reason) VALUES(?,?,?,?,?) "
            "ON CONFLICT(platform, login) DO UPDATE SET until_ts=excluded.until_ts, "
            "strikes=excluded.strikes, reason=excluded.reason",
            (platform.value, login, until.isoformat(), strikes, reason),
        )
        self.conn.commit()

    def cooldown_until(self, platform: Platform, login: str) -> datetime | None:
        row = self.conn.execute(
            "SELECT until_ts FROM cooldowns WHERE platform=? AND login=?", (platform.value, login)
        ).fetchone()
        if not row:
            return None
        try:
            return datetime.fromisoformat(row["until_ts"])
        except ValueError:
            return None

    def clear_cooldown(self, platform: Platform, login: str) -> None:
        self.conn.execute(
            "DELETE FROM cooldowns WHERE platform=? AND login=?", (platform.value, login)
        )
        self.conn.commit()

    # ---------- sessions ----------

    def open_session(self, platform: Platform, campaign_id: str, channel: str, engine: str,
                     minutes_start: int) -> int:
        cur = self.conn.execute(
            "INSERT INTO sessions(platform, campaign_id, channel, engine, started_at, minutes_start) "
            "VALUES(?,?,?,?,?,?)",
            (platform.value, campaign_id, channel, engine, utcnow().isoformat(), minutes_start),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def close_session(self, session_id: int, minutes_end: int, reason: str) -> None:
        self.conn.execute(
            "UPDATE sessions SET ended_at=?, minutes_end=?, end_reason=? WHERE id=?",
            (utcnow().isoformat(), minutes_end, reason, session_id),
        )
        self.conn.commit()

    # ---------- audit ----------

    def decide(self, platform: Platform, kind: str, detail: Any, campaign_id: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO decisions(ts, platform, campaign_id, kind, detail) VALUES(?,?,?,?,?)",
            (
                utcnow().isoformat(),
                platform.value,
                campaign_id,
                kind,
                json.dumps(detail, default=str),
            ),
        )
        self.conn.commit()

    def decisions(self, limit: int = 40) -> list[sqlite3.Row]:
        return list(
            self.conn.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,))
        )

    def audit(self, platform: Platform, method: str, url: str, status: int | None,
              ms: int, note: str = "") -> None:
        with self._audit_lock:
            self.conn.execute(
                "INSERT INTO http_audit(ts, platform, method, url, status, ms, note) VALUES(?,?,?,?,?,?,?)",
                (utcnow().isoformat(), platform.value, method, url, status, ms, note),
            )
            self.conn.commit()

    def prune(self, keep_days: int = 14) -> None:
        cutoff = (utcnow() - timedelta(days=keep_days)).isoformat()
        self.conn.execute("DELETE FROM decisions WHERE ts < ?", (cutoff,))
        self.conn.execute("DELETE FROM http_audit WHERE ts < ?", (cutoff,))
        self.conn.commit()


def counts(store: Store) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in ("campaigns", "rewards", "channels", "sessions", "decisions", "http_audit"):
        out[table] = store.conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
    return out


def _unused(_: Iterable[Any]) -> None:  # pragma: no cover - keeps linters honest
    return None
