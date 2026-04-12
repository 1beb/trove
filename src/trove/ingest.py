"""JSONL parser and SQLite ingest for Claude Code conversation data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


# Line types we care about
INGESTABLE_TYPES = {"user", "assistant"}
SKIP_TYPES = {"queue-operation", "attachment", "file-history-snapshot", "permission-mode", "system"}


def parse_iso_timestamp(ts: str) -> int:
    """Parse ISO 8601 timestamp to Unix epoch seconds."""
    if not ts:
        return 0
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except (ValueError, TypeError):
        return 0


def extract_content(message: dict) -> tuple[str, list[dict]]:
    """Extract text content and tool_use blocks from a message.

    Returns (text_content, tool_use_blocks).
    Text content excludes thinking blocks.
    """
    raw = message.get("content", "")

    if isinstance(raw, str):
        return raw, []

    if not isinstance(raw, list):
        return "", []

    text_parts = []
    tool_uses = []

    for block in raw:
        block_type = block.get("type", "")
        if block_type == "text":
            text_parts.append(block.get("text", ""))
        elif block_type == "tool_use":
            tool_uses.append(block)
        # Skip thinking, tool_result, and other block types

    return "\n".join(text_parts), tool_uses


def decode_project_dir(encoded: str) -> str:
    """Decode a Claude Code encoded directory name back to a path.

    e.g., '-home-alice-projects-foo' -> '/home/alice/projects/foo'

    Caveat: ambiguous for paths with real dashes. We store both forms.
    """
    if not encoded:
        return ""
    # Strip leading dash, replace remaining dashes with /
    # This is a heuristic -- not perfectly reversible
    if encoded.startswith("-"):
        return "/" + encoded[1:].replace("-", "/")
    return encoded.replace("-", "/")


def ingest_jsonl_file(
    conn: sqlite3.Connection,
    file_path: Path,
    machine: str,
    project_encoded: str,
) -> dict:
    """Ingest a single JSONL file into the database.

    Returns stats dict with counts of messages, tool_calls, etc.
    """
    session_id = file_path.stem  # filename without .jsonl is the session UUID
    project = decode_project_dir(project_encoded)

    stats = {"messages": 0, "tool_calls": 0, "tokens": 0, "skipped": 0}

    # Check ingest state for resume offset
    row = conn.execute(
        "SELECT last_offset FROM _ingest_state WHERE file_path = ?",
        (str(file_path),),
    ).fetchone()
    offset = row[0] if row else 0

    file_size = file_path.stat().st_size
    if offset >= file_size:
        return stats  # Nothing new

    # Session tracking
    session_started = None
    session_ended = None
    session_meta: dict = {}
    msg_count = 0
    tool_count = 0

    with open(file_path, "r") as f:
        if offset > 0:
            f.seek(offset)

        for line in f:
            line = line.strip()
            if not line:
                continue

            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                stats["skipped"] += 1
                continue

            line_type = obj.get("type", "")

            if line_type not in INGESTABLE_TYPES:
                stats["skipped"] += 1
                continue

            # Extract common fields
            uuid = obj.get("uuid", "")
            if not uuid:
                stats["skipped"] += 1
                continue

            timestamp_str = obj.get("timestamp", "")
            timestamp = parse_iso_timestamp(timestamp_str)
            parent_uuid = obj.get("parentUuid")
            is_sidechain = bool(obj.get("isSidechain", False))
            cwd = obj.get("cwd", "")
            git_branch = obj.get("gitBranch", "")
            entrypoint = obj.get("entrypoint", "")
            version = obj.get("version", "")
            slug = obj.get("slug", "")

            # Extract message content
            message = obj.get("message", {})
            role = message.get("role", line_type)
            content, tool_uses = extract_content(message)
            model = message.get("model", "")
            stop_reason = message.get("stop_reason")
            request_id = obj.get("requestId", "")

            # Track session bounds
            if timestamp:
                if session_started is None or timestamp < session_started:
                    session_started = timestamp
                if session_ended is None or timestamp > session_ended:
                    session_ended = timestamp

            # Capture session metadata from first message
            if not session_meta:
                session_meta = {
                    "project": project,
                    "cwd": cwd,
                    "entrypoint": entrypoint,
                    "git_branch": git_branch,
                    "model": model,
                    "version": version,
                    "slug": slug,
                }

            # Insert message
            conn.execute(
                """INSERT OR IGNORE INTO messages
                   (id, session_id, parent_uuid, machine, project, role, content,
                    type, timestamp, git_branch, cwd, model, is_sidechain,
                    request_id, stop_reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    uuid, session_id, parent_uuid, machine, project, role, content,
                    line_type, timestamp, git_branch, cwd, model, is_sidechain,
                    request_id, stop_reason,
                ),
            )

            # Insert into FTS
            conn.execute(
                """INSERT OR IGNORE INTO messages_fts
                   (message_id, session_id, machine, project, role, content)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (uuid, session_id, machine, project, role, content),
            )

            msg_count += 1
            stats["messages"] += 1

            # Insert tool calls
            for tool in tool_uses:
                tool_id = tool.get("id", "")
                if tool_id:
                    conn.execute(
                        """INSERT OR IGNORE INTO tool_calls
                           (id, message_uuid, session_id, tool_name, input_json, timestamp)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            tool_id, uuid, session_id,
                            tool.get("name", ""),
                            json.dumps(tool.get("input", {})),
                            timestamp,
                        ),
                    )
                    tool_count += 1
                    stats["tool_calls"] += 1

            # Insert token usage for assistant messages
            usage = message.get("usage")
            if usage and line_type == "assistant":
                conn.execute(
                    """INSERT OR IGNORE INTO message_tokens
                       (message_uuid, session_id, model, input_tokens, output_tokens,
                        cache_creation, cache_read, service_tier, speed)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        uuid, session_id, model,
                        usage.get("input_tokens", 0),
                        usage.get("output_tokens", 0),
                        usage.get("cache_creation_input_tokens", 0),
                        usage.get("cache_read_input_tokens", 0),
                        usage.get("service_tier", ""),
                        usage.get("speed", ""),
                    ),
                )
                stats["tokens"] += 1

    # Update session record
    if session_meta:
        conn.execute(
            """INSERT INTO sessions (id, machine, project, cwd, started_at, ended_at,
                   message_count, tool_call_count, entrypoint, git_branch, model, version, slug)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   ended_at = MAX(COALESCE(ended_at, 0), excluded.ended_at),
                   message_count = message_count + excluded.message_count,
                   tool_call_count = tool_call_count + excluded.tool_call_count,
                   slug = COALESCE(NULLIF(excluded.slug, ''), slug),
                   model = COALESCE(NULLIF(excluded.model, ''), model),
                   version = COALESCE(NULLIF(excluded.version, ''), version)""",
            (
                session_id, machine, session_meta["project"], session_meta["cwd"],
                session_started, session_ended, msg_count, tool_count,
                session_meta["entrypoint"], session_meta["git_branch"],
                session_meta["model"], session_meta["version"], session_meta["slug"],
            ),
        )

    # Update ingest state
    new_offset = file_path.stat().st_size
    conn.execute(
        """INSERT INTO _ingest_state (file_path, last_offset, last_modified, machine)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(file_path) DO UPDATE SET
               last_offset = excluded.last_offset,
               last_modified = excluded.last_modified""",
        (str(file_path), new_offset, int(file_path.stat().st_mtime), machine),
    )

    conn.commit()
    return stats


def ingest_session_metadata(conn: sqlite3.Connection, sessions_dir: Path, machine: str) -> int:
    """Ingest session metadata from ~/.claude/sessions/*.json files.

    Updates sessions with 'kind' and authoritative 'startedAt'.
    Returns count of sessions updated.
    """
    if not sessions_dir.exists():
        return 0

    count = 0
    for json_file in sessions_dir.glob("*.json"):
        try:
            with open(json_file) as f:
                meta = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue

        session_id = meta.get("sessionId", "")
        if not session_id:
            continue

        kind = meta.get("kind", "")
        started_at = meta.get("startedAt")
        if started_at:
            # Convert milliseconds to seconds
            started_at = started_at // 1000

        conn.execute(
            """UPDATE sessions SET
                   kind = COALESCE(?, kind),
                   started_at = COALESCE(?, started_at)
               WHERE id = ? AND machine = ?""",
            (kind, started_at, session_id, machine),
        )
        count += 1

    conn.commit()
    return count


def ingest_directory(
    conn: sqlite3.Connection,
    projects_dir: Path,
    machine: str,
    sessions_dir: Path | None = None,
) -> dict:
    """Ingest all JSONL files from a projects directory.

    Args:
        conn: SQLite connection
        projects_dir: Path to projects/ directory (contains encoded-cwd subdirs)
        machine: Machine name for attribution
        sessions_dir: Optional path to sessions/ directory for metadata enrichment
    """
    total_stats = {"messages": 0, "tool_calls": 0, "tokens": 0, "skipped": 0, "files": 0}

    if not projects_dir.exists():
        return total_stats

    for project_dir in projects_dir.iterdir():
        if not project_dir.is_dir():
            continue

        project_encoded = project_dir.name

        for jsonl_file in project_dir.glob("*.jsonl"):
            stats = ingest_jsonl_file(conn, jsonl_file, machine, project_encoded)
            for k in ("messages", "tool_calls", "tokens", "skipped"):
                total_stats[k] += stats[k]
            if stats["messages"] > 0:
                total_stats["files"] += 1

    # Enrich sessions with metadata
    if sessions_dir:
        ingest_session_metadata(conn, sessions_dir, machine)

    return total_stats
