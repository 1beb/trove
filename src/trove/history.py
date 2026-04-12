"""Ingest history.jsonl and sessions-index.json for older conversation metadata."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def ingest_history_jsonl(conn: sqlite3.Connection, history_path: Path, machine: str) -> int:
    """Ingest history.jsonl entries as lightweight message records.

    history.jsonl contains user prompts with timestamps but not full conversations.
    We store these as messages with role='user' and type='history' to distinguish
    them from full conversation data.

    Returns count of entries ingested.
    """
    if not history_path.exists():
        return 0

    count = 0
    with open(history_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            display = entry.get("display", "")
            if not display or len(display) < 3:
                continue

            timestamp = entry.get("timestamp", 0)
            if timestamp > 1e12:
                timestamp = int(timestamp / 1000)

            session_id = entry.get("sessionId", "")
            project = entry.get("project", "")

            # Generate a stable ID from timestamp + content hash
            import hashlib
            content_hash = hashlib.md5(f"{timestamp}{display}".encode()).hexdigest()[:16]
            msg_id = f"history-{content_hash}"

            conn.execute(
                """INSERT OR IGNORE INTO messages
                   (id, session_id, parent_uuid, machine, project, role, content,
                    type, timestamp, git_branch, cwd, model, is_sidechain,
                    request_id, stop_reason)
                   VALUES (?, ?, NULL, ?, ?, 'user', ?, 'history', ?, NULL, ?, NULL, 0, NULL, NULL)""",
                (msg_id, session_id or msg_id, machine, project, display, timestamp, project),
            )

            # Also index in FTS
            conn.execute(
                """INSERT OR IGNORE INTO messages_fts
                   (message_id, session_id, machine, project, role, content)
                   VALUES (?, ?, ?, ?, 'user', ?)""",
                (msg_id, session_id or msg_id, machine, project, display),
            )

            count += 1

    conn.commit()
    return count


def ingest_sessions_index(conn: sqlite3.Connection, index_path: Path, machine: str) -> int:
    """Ingest sessions-index.json for metadata about deleted sessions.

    These sessions no longer have JSONL files but the index preserves
    session IDs, dates, summaries, and message counts.

    Returns count of sessions ingested.
    """
    if not index_path.exists():
        return 0

    with open(index_path) as f:
        data = json.load(f)

    entries = data.get("entries", [])
    count = 0

    for entry in entries:
        session_id = entry.get("sessionId", "")
        if not session_id:
            continue

        created = entry.get("created", "")
        modified = entry.get("modified", "")
        summary = entry.get("summary", "")
        message_count = entry.get("messageCount", 0)
        git_branch = entry.get("gitBranch", "")
        project_path = entry.get("projectPath", "")
        first_prompt = entry.get("firstPrompt", "")

        # Parse timestamps
        started_at = _parse_iso(created)
        ended_at = _parse_iso(modified)

        conn.execute(
            """INSERT OR IGNORE INTO sessions
               (id, machine, project, cwd, started_at, ended_at,
                message_count, tool_call_count, entrypoint, git_branch,
                model, version, slug, kind)
               VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, NULL, NULL,
                       ?, 'archived')""",
            (
                session_id, machine, project_path, project_path,
                started_at, ended_at, message_count, git_branch,
                summary,  # use summary as slug for display
            ),
        )
        count += 1

    conn.commit()
    return count


def _parse_iso(ts: str) -> int:
    """Parse ISO 8601 timestamp to Unix epoch seconds."""
    if not ts:
        return 0
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except (ValueError, TypeError):
        return 0


def ingest_all_history(
    conn: sqlite3.Connection,
    claude_dir: Path,
    machine: str,
) -> dict:
    """Ingest all historical data from a machine's ~/.claude/ directory.

    Returns stats dict.
    """
    stats = {"history_entries": 0, "sessions_indexed": 0}

    # Ingest history.jsonl
    history_path = claude_dir / "history.jsonl"
    stats["history_entries"] = ingest_history_jsonl(conn, history_path, machine)

    # Ingest all sessions-index.json files
    projects_dir = claude_dir / "projects"
    if projects_dir.exists():
        for project_dir in projects_dir.iterdir():
            if not project_dir.is_dir():
                continue
            index_path = project_dir / "sessions-index.json"
            if index_path.exists():
                stats["sessions_indexed"] += ingest_sessions_index(
                    conn, index_path, machine
                )

    return stats
