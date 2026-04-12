"""FTS5 full-text search interface for conversation messages."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def search(
    conn: sqlite3.Connection,
    query: str,
    machine: str | None = None,
    project: str | None = None,
    role: str | None = None,
    after: str | None = None,
    before: str | None = None,
    limit: int = 20,
    output_format: str = "table",
    snippet_length: int = 200,
) -> list[dict]:
    """Search messages using FTS5 MATCH, returning results grouped by session.

    Args:
        conn: SQLite connection with row_factory=sqlite3.Row.
        query: FTS5 query string.
        machine: Filter to a specific machine name.
        project: Filter to a specific project path.
        role: Filter to a specific message role (user/assistant).
        after: ISO timestamp or date string -- only messages after this time.
        before: ISO timestamp or date string -- only messages before this time.
        limit: Maximum number of sessions to return.
        output_format: "table", "json", or "sessions".
        snippet_length: Max characters for snippet() output.

    Returns:
        List of dicts, each representing a session with matching snippets.
    """
    params: list = []

    # Build the core query: FTS match joined to messages for metadata
    sql = """
        SELECT
            m.session_id,
            m.machine,
            m.project,
            m.role,
            m.timestamp,
            m.git_branch,
            s.slug,
            s.started_at,
            s.ended_at,
            s.message_count,
            s.tool_call_count,
            s.entrypoint,
            snippet(messages_fts, 5, '>>>', '<<<', '...', {tokens}) AS snippet,
            bm25(messages_fts) AS rank
        FROM messages_fts
        JOIN messages m ON messages_fts.message_id = m.id
        LEFT JOIN sessions s ON m.session_id = s.id
        WHERE messages_fts MATCH ?
    """.format(tokens=max(1, snippet_length // 4))

    params.append(query)

    if machine is not None:
        sql += " AND m.machine = ?"
        params.append(machine)
    if project is not None:
        sql += " AND m.project = ?"
        params.append(project)
    if role is not None:
        sql += " AND m.role = ?"
        params.append(role)
    if after is not None:
        sql += " AND m.timestamp >= ?"
        params.append(_parse_timestamp(after))
    if before is not None:
        sql += " AND m.timestamp <= ?"
        params.append(_parse_timestamp(before))

    sql += " ORDER BY rank"

    rows = conn.execute(sql, params).fetchall()

    # Group by session
    sessions: dict[str, dict] = {}
    for row in rows:
        sid = row["session_id"]
        if sid not in sessions:
            sessions[sid] = {
                "session_id": sid,
                "machine": row["machine"],
                "project": row["project"],
                "git_branch": row["git_branch"],
                "slug": row["slug"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "message_count": row["message_count"],
                "tool_call_count": row["tool_call_count"],
                "entrypoint": row["entrypoint"],
                "snippets": [],
            }
        sessions[sid]["snippets"].append({
            "role": row["role"],
            "timestamp": row["timestamp"],
            "snippet": row["snippet"],
            "rank": row["rank"],
        })

    results = list(sessions.values())[:limit]

    if output_format == "sessions":
        return [
            {
                "session_id": r["session_id"],
                "machine": r["machine"],
                "project": r["project"],
                "git_branch": r["git_branch"],
                "slug": r["slug"],
                "started_at": r["started_at"],
                "ended_at": r["ended_at"],
                "message_count": r["message_count"],
                "tool_call_count": r["tool_call_count"],
                "entrypoint": r["entrypoint"],
            }
            for r in results
        ]

    return results


def format_results(results: list[dict], fmt: str = "table") -> str:
    """Format search results for display.

    Args:
        results: Output from search().
        fmt: "table" for human-readable, "json" for JSON string.

    Returns:
        Formatted string.
    """
    if fmt == "json":
        import json
        return json.dumps(results, indent=2, default=str)

    if not results:
        return "No results found."

    lines: list[str] = []
    for i, session in enumerate(results):
        if i > 0:
            lines.append("")

        slug = session.get("slug") or "(no slug)"
        machine = session.get("machine") or "?"
        project = session.get("project") or ""
        branch = session.get("git_branch") or ""
        ended = _format_epoch(session.get("ended_at"))
        msg_count = session.get("message_count", 0)
        tool_count = session.get("tool_call_count", 0)

        header = f"[{machine}] {slug}"
        if project:
            header += f"  {project}"
        if branch:
            header += f"  ({branch})"

        lines.append(header)
        lines.append(
            f"  session: {session['session_id']}  "
            f"msgs: {msg_count}  tools: {tool_count}  last: {ended}"
        )

        snippets = session.get("snippets", [])
        for snip in snippets:
            role = snip.get("role", "?")
            text = snip.get("snippet", "").replace("\n", " ").strip()
            lines.append(f"  [{role}] {text}")

    return "\n".join(lines)


def _parse_timestamp(value: str) -> int:
    """Parse a timestamp string to Unix epoch seconds.

    Accepts ISO 8601 datetime strings or date-only strings (YYYY-MM-DD).
    """
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except ValueError:
        pass

    # Try date-only
    try:
        dt = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        return 0


def _format_epoch(epoch: int | None) -> str:
    """Format a Unix epoch timestamp as a human-readable datetime string."""
    if not epoch:
        return "unknown"
    dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M UTC")
