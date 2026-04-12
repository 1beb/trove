"""SQLite database schema, connection, and migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA_SQL = """
-- Core conversation data
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    parent_uuid     TEXT,
    machine         TEXT NOT NULL,
    project         TEXT,
    role            TEXT,
    content         TEXT,
    type            TEXT,
    timestamp       INTEGER NOT NULL,
    git_branch      TEXT,
    cwd             TEXT,
    model           TEXT,
    is_sidechain    BOOLEAN DEFAULT 0,
    request_id      TEXT,
    stop_reason     TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp);
CREATE INDEX IF NOT EXISTS idx_messages_machine ON messages(machine);

CREATE TABLE IF NOT EXISTS sessions (
    id              TEXT PRIMARY KEY,
    machine         TEXT NOT NULL,
    project         TEXT,
    cwd             TEXT,
    started_at      INTEGER,
    ended_at        INTEGER,
    message_count   INTEGER DEFAULT 0,
    tool_call_count INTEGER DEFAULT 0,
    entrypoint      TEXT,
    git_branch      TEXT,
    model           TEXT,
    version         TEXT,
    slug            TEXT,
    kind            TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_machine ON sessions(machine);
CREATE INDEX IF NOT EXISTS idx_sessions_ended ON sessions(ended_at);

CREATE TABLE IF NOT EXISTS tool_calls (
    id              TEXT PRIMARY KEY,
    message_uuid    TEXT NOT NULL REFERENCES messages(id),
    session_id      TEXT NOT NULL,
    tool_name       TEXT NOT NULL,
    input_json      TEXT,
    timestamp       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tool_calls_session ON tool_calls(session_id);
CREATE INDEX IF NOT EXISTS idx_tool_calls_tool ON tool_calls(tool_name);

CREATE TABLE IF NOT EXISTS message_tokens (
    message_uuid    TEXT PRIMARY KEY REFERENCES messages(id),
    session_id      TEXT NOT NULL,
    model           TEXT,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cache_creation  INTEGER,
    cache_read      INTEGER,
    service_tier    TEXT,
    speed           TEXT
);

CREATE TABLE IF NOT EXISTS ccusage_daily (
    date            TEXT,
    machine         TEXT,
    model           TEXT,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cache_creation  INTEGER,
    cache_read      INTEGER,
    total_tokens    INTEGER,
    cost_usd        REAL,
    PRIMARY KEY (date, machine, model)
);

CREATE TABLE IF NOT EXISTS usage_limits (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       INTEGER NOT NULL,
    machine         TEXT,
    plan            TEXT,
    rate_limit_tier TEXT,
    session_pct     REAL,
    weekly_pct      REAL,
    weekly_reset_at INTEGER,
    raw_json        TEXT
);

CREATE TABLE IF NOT EXISTS message_embeddings (
    message_id  TEXT PRIMARY KEY REFERENCES messages(id),
    embedding   BLOB,
    model       TEXT,
    created_at  INTEGER
);

CREATE TABLE IF NOT EXISTS _ingest_state (
    file_path       TEXT PRIMARY KEY,
    last_offset     INTEGER DEFAULT 0,
    last_modified   INTEGER,
    machine         TEXT
);

CREATE TABLE IF NOT EXISTS _schema_version (
    version INTEGER NOT NULL
);

-- Views
CREATE VIEW IF NOT EXISTS usage_summary AS
SELECT
    date,
    SUM(cost_usd) as total_cost,
    SUM(total_tokens) as total_tokens,
    SUM(input_tokens) as total_input,
    SUM(output_tokens) as total_output,
    GROUP_CONCAT(DISTINCT machine) as machines_active
FROM ccusage_daily
GROUP BY date;

CREATE VIEW IF NOT EXISTS weekly_value AS
SELECT
    date(timestamp, 'unixepoch') as date,
    plan,
    rate_limit_tier,
    weekly_pct,
    (SELECT total_cost FROM usage_summary u
     WHERE u.date = date(l.timestamp, 'unixepoch')) as daily_spend
FROM usage_limits l
ORDER BY timestamp;
"""

FTS_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    message_id UNINDEXED,
    session_id UNINDEXED,
    machine UNINDEXED,
    project UNINDEXED,
    role UNINDEXED,
    content,
    tokenize='porter unicode61'
);
"""


def get_connection(db_path: Path) -> sqlite3.Connection:
    """Get a SQLite connection with WAL mode and foreign keys enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> sqlite3.Connection:
    """Initialize the database with the full schema."""
    conn = get_connection(db_path)

    # Check if schema already exists
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='_schema_version'"
    )
    if cursor.fetchone() is None:
        # Fresh database
        conn.executescript(SCHEMA_SQL)
        conn.executescript(FTS_SQL)
        conn.execute("INSERT INTO _schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        conn.commit()
    else:
        # Check version for future migrations
        row = conn.execute("SELECT version FROM _schema_version").fetchone()
        current = row[0] if row else 0
        if current < SCHEMA_VERSION:
            _migrate(conn, current, SCHEMA_VERSION)

    return conn


def _migrate(conn: sqlite3.Connection, from_version: int, to_version: int) -> None:
    """Run migrations between schema versions."""
    # Future migrations go here
    conn.execute("UPDATE _schema_version SET version = ?", (to_version,))
    conn.commit()
