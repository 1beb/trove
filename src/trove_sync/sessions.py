"""Session listing and resume command generation."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from trove_sync.config import Machine


def list_sessions(
    conn: sqlite3.Connection,
    machine: str | None = None,
    limit: int = 10,
    search_term: str | None = None,
) -> list[dict]:
    """List sessions ordered by most recently active.

    Args:
        conn: SQLite connection with row_factory=sqlite3.Row.
        machine: Filter to a specific machine name.
        limit: Maximum number of sessions to return.
        search_term: If provided, only return sessions containing matching
                     messages (via FTS5).

    Returns:
        List of session dicts with metadata and counts.
    """
    params: list = []

    if search_term is not None:
        sql = """
            SELECT DISTINCT
                s.id,
                s.machine,
                s.project,
                s.git_branch,
                s.slug,
                s.started_at,
                s.ended_at,
                s.message_count,
                s.tool_call_count,
                s.entrypoint
            FROM sessions s
            JOIN messages_fts fts ON fts.session_id = s.id
            WHERE fts MATCH ?
        """
        params.append(search_term)
    else:
        sql = """
            SELECT
                s.id,
                s.machine,
                s.project,
                s.git_branch,
                s.slug,
                s.started_at,
                s.ended_at,
                s.message_count,
                s.tool_call_count,
                s.entrypoint
            FROM sessions s
            WHERE 1=1
        """

    if machine is not None:
        sql += " AND s.machine = ?"
        params.append(machine)

    sql += " ORDER BY s.ended_at DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(sql, params).fetchall()

    return [
        {
            "id": row["id"],
            "machine": row["machine"],
            "project": row["project"],
            "git_branch": row["git_branch"],
            "slug": row["slug"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "message_count": row["message_count"],
            "tool_call_count": row["tool_call_count"],
            "entrypoint": row["entrypoint"],
        }
        for row in rows
    ]


def format_resume(
    sessions: list[dict],
    self_machine: str,
    machines_config: list[Machine],
) -> str:
    """Format sessions with resume commands for display.

    For local sessions, produces:  claude --resume {session_id}
    For remote sessions, produces: ssh {user}@{host} -t "claude --resume {session_id}"

    Args:
        sessions: Output from list_sessions().
        self_machine: Name of the current machine.
        machines_config: List of Machine dataclass instances for SSH lookup.

    Returns:
        Formatted multi-line string.
    """
    if not sessions:
        return "No sessions found."

    # Build lookup from machine name to Machine config
    machine_lookup: dict[str, Machine] = {m.name: m for m in machines_config}

    lines: list[str] = []
    for i, s in enumerate(sessions):
        if i > 0:
            lines.append("")

        slug = s.get("slug") or "(no slug)"
        machine = s.get("machine") or "?"
        project = s.get("project") or ""
        branch = s.get("git_branch") or ""
        last_active = _format_epoch(s.get("ended_at"))
        msg_count = s.get("message_count", 0)
        session_id = s["id"]

        header = f"[{machine}] {slug}"
        if project:
            header += f"  {project}"
        if branch:
            header += f"  ({branch})"

        lines.append(header)
        lines.append(f"  last active: {last_active}  messages: {msg_count}")

        # Generate resume command
        if machine == self_machine:
            cmd = f"claude --resume {session_id}"
        else:
            m = machine_lookup.get(machine)
            if m is not None:
                cmd = f'ssh {m.user}@{m.host} -t "claude --resume {session_id}"'
            else:
                cmd = f"claude --resume {session_id}  # (machine '{machine}' not in config)"

        lines.append(f"  $ {cmd}")

    return "\n".join(lines)


def _format_epoch(epoch: int | None) -> str:
    """Format a Unix epoch timestamp as a human-readable datetime string."""
    if not epoch:
        return "unknown"
    dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M UTC")
