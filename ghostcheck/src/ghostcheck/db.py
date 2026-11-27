"""SQLite storage. One local file; no server."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,           -- Gmail message id (or hash for mbox)
    thread_id       TEXT,
    from_addr       TEXT,
    from_domain     TEXT,
    subject         TEXT,
    snippet         TEXT,
    received_at     TEXT NOT NULL,              -- ISO-8601 UTC
    prefilter_score INTEGER,
    state           TEXT NOT NULL               -- skipped | classified | error
);

CREATE TABLE IF NOT EXISTS applications (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    company           TEXT NOT NULL,
    company_norm      TEXT NOT NULL,
    role              TEXT,
    req_id            TEXT,
    ats               TEXT,
    stage             TEXT NOT NULL,
    status            TEXT NOT NULL,
    source            TEXT NOT NULL,            -- email | inferred | manual
    created_at        TEXT NOT NULL,
    last_event_at     TEXT NOT NULL,
    status_changed_at TEXT,
    p_alive           REAL,
    manual_status     TEXT,                     -- user override; wins over everything
    notes             TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE,
    message_id     TEXT REFERENCES messages(id),
    kind           TEXT NOT NULL,
    stage          TEXT,
    confidence     REAL,
    company        TEXT,
    role           TEXT,
    req_id         TEXT,
    ats            TEXT,
    event_at       TEXT NOT NULL,
    summary        TEXT,
    match_method   TEXT,
    needs_review   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS app_threads (
    thread_id      TEXT PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_app ON events(application_id, event_at);
CREATE INDEX IF NOT EXISTS idx_apps_company ON applications(company_norm);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def from_iso(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
