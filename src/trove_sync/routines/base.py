"""Base routine infrastructure: DB queries that extract raw material for LLM synthesis."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def get_all_corrections(conn: sqlite3.Connection) -> list[dict]:
    """Find messages where the user corrected the assistant.

    Looks for patterns: short user messages following assistant messages,
    containing correction signals.
    """
    rows = conn.execute("""
        SELECT
            m.id, m.content, m.role, m.session_id, m.timestamp,
            m.machine, m.project, m.cwd,
            prev.content as prev_content, prev.role as prev_role
        FROM messages m
        LEFT JOIN messages prev ON prev.id = m.parent_uuid
        WHERE m.role = 'user'
          AND m.content IS NOT NULL
          AND length(m.content) > 2
          AND length(m.content) < 500
          AND (
              m.content LIKE '%no,%'
              OR m.content LIKE '%wrong%'
              OR m.content LIKE '%don''t%'
              OR m.content LIKE '%stop%'
              OR m.content LIKE '%not what%'
              OR m.content LIKE '%I said%'
              OR m.content LIKE '%I want%'
              OR m.content LIKE '%actually%'
              OR m.content LIKE '%instead%'
              OR m.content LIKE '%please don%'
              OR m.content LIKE '%that''s not%'
              OR m.content LIKE '%why did you%'
              OR m.content LIKE '%why are you%'
              OR m.content LIKE '%ugh%'
              OR m.content LIKE '%hold on%'
              OR m.content LIKE '%wait%no%'
          )
        ORDER BY m.timestamp DESC
    """).fetchall()

    return [
        {
            "id": r[0], "content": r[1], "role": r[2], "session_id": r[3],
            "timestamp": r[4], "machine": r[5], "project": r[6], "cwd": r[7],
            "prev_content": r[8], "prev_role": r[9],
        }
        for r in rows
    ]


def get_frustration_events(conn: sqlite3.Connection) -> list[dict]:
    """Find messages indicating user frustration with the AI.

    Stronger signals than corrections -- emotional content.
    """
    rows = conn.execute("""
        SELECT
            m.id, m.content, m.session_id, m.timestamp,
            m.machine, m.project,
            s.slug, s.message_count
        FROM messages m
        LEFT JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user'
          AND m.content IS NOT NULL
          AND (
              m.content LIKE '%wrong%'
              OR m.content LIKE '%ugh%'
              OR m.content LIKE '%stop%doing%'
              OR m.content LIKE '%not what I%'
              OR m.content LIKE '%I already%told%'
              OR m.content LIKE '%why did you%'
              OR m.content LIKE '%why are you%'
              OR m.content LIKE '%that''s wrong%'
              OR m.content LIKE '%no no no%'
              OR m.content LIKE '%just do%'
              OR m.content LIKE '%sigh%'
              OR m.content LIKE '%come on%'
              OR m.content LIKE '%for the love%'
              OR m.content LIKE '%how many times%'
          )
          AND length(m.content) < 300
        ORDER BY m.timestamp DESC
    """).fetchall()

    return [
        {
            "id": r[0], "content": r[1], "session_id": r[2],
            "timestamp": r[3], "machine": r[4], "project": r[5],
            "slug": r[6], "session_messages": r[7],
        }
        for r in rows
    ]


def get_user_topics(conn: sqlite3.Connection, min_length: int = 100) -> list[dict]:
    """Get substantive user messages for topic/interest analysis."""
    rows = conn.execute("""
        SELECT
            m.id, m.content, m.session_id, m.timestamp,
            m.machine, m.project, m.git_branch,
            s.slug
        FROM messages m
        LEFT JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user'
          AND m.content IS NOT NULL
          AND length(m.content) >= ?
          AND m.content NOT LIKE '<%'
          AND m.content NOT LIKE '<local-command%'
          AND m.content NOT LIKE '<command-%'
        ORDER BY m.timestamp DESC
    """, (min_length,)).fetchall()

    return [
        {
            "id": r[0], "content": r[1], "session_id": r[2],
            "timestamp": r[3], "machine": r[4], "project": r[5],
            "git_branch": r[6], "slug": r[7],
        }
        for r in rows
    ]


def get_session_summaries(conn: sqlite3.Connection) -> list[dict]:
    """Get all sessions with metadata for analysis."""
    rows = conn.execute("""
        SELECT
            s.id, s.machine, s.project, s.cwd, s.started_at, s.ended_at,
            s.message_count, s.tool_call_count, s.entrypoint,
            s.git_branch, s.model, s.version, s.slug, s.kind
        FROM sessions s
        ORDER BY s.ended_at DESC
    """).fetchall()

    return [
        {
            "id": r[0], "machine": r[1], "project": r[2], "cwd": r[3],
            "started_at": r[4], "ended_at": r[5], "message_count": r[6],
            "tool_call_count": r[7], "entrypoint": r[8], "git_branch": r[9],
            "model": r[10], "version": r[11], "slug": r[12], "kind": r[13],
        }
        for r in rows
    ]


def get_tool_usage_summary(conn: sqlite3.Connection) -> list[dict]:
    """Get tool usage aggregated by tool name and machine."""
    rows = conn.execute("""
        SELECT tool_name, t.session_id, s.machine, s.project, COUNT(*) as cnt
        FROM tool_calls t
        LEFT JOIN sessions s ON t.session_id = s.id
        GROUP BY tool_name, t.session_id, s.machine, s.project
        ORDER BY cnt DESC
    """).fetchall()

    return [
        {"tool_name": r[0], "session_id": r[1], "machine": r[2],
         "project": r[3], "count": r[4]}
        for r in rows
    ]


def get_projects_summary(conn: sqlite3.Connection) -> list[dict]:
    """Get project-level summaries."""
    rows = conn.execute("""
        SELECT
            project,
            COUNT(*) as session_count,
            SUM(message_count) as total_messages,
            SUM(tool_call_count) as total_tools,
            MIN(started_at) as first_session,
            MAX(ended_at) as last_session,
            GROUP_CONCAT(DISTINCT machine) as machines
        FROM sessions
        WHERE project IS NOT NULL AND project != ''
        GROUP BY project
        ORDER BY total_messages DESC
    """).fetchall()

    return [
        {
            "project": r[0], "session_count": r[1], "total_messages": r[2],
            "total_tools": r[3], "first_session": r[4], "last_session": r[5],
            "machines": r[6],
        }
        for r in rows
    ]


def get_token_summary(conn: sqlite3.Connection) -> dict:
    """Get overall token usage statistics."""
    row = conn.execute("""
        SELECT
            COUNT(*) as total_turns,
            SUM(input_tokens) as total_input,
            SUM(output_tokens) as total_output,
            SUM(cache_creation) as total_cache_create,
            SUM(cache_read) as total_cache_read,
            COUNT(DISTINCT session_id) as sessions_with_tokens
        FROM message_tokens
    """).fetchone()

    return {
        "total_turns": row[0], "total_input": row[1], "total_output": row[2],
        "total_cache_create": row[3], "total_cache_read": row[4],
        "sessions_with_tokens": row[5],
    }


def format_timestamp(epoch: int | None) -> str:
    """Format epoch to readable date."""
    if not epoch:
        return "unknown"
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
