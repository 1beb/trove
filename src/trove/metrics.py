"""Prometheus metrics endpoint for trove."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from prometheus_client import Gauge, start_http_server


def create_metrics() -> dict:
    """Create and return all Prometheus metric objects."""
    return {
        # =====================================================================
        # VOLUME METRICS -- raw counts of what's in the trove
        # =====================================================================
        "sessions_total": Gauge(
            "trove_sessions_total",
            "Total number of sessions",
            ["machine"],
        ),
        "messages_total": Gauge(
            "trove_messages_total",
            "Total number of messages",
            ["machine", "role"],
        ),
        "tokens_total": Gauge(
            "trove_tokens_total",
            "Total number of tokens",
            ["machine", "model", "type"],
        ),
        "tool_calls_total": Gauge(
            "trove_tool_calls_total",
            "Total tool calls by tool name",
            ["tool_name", "machine"],
        ),
        "embeddings_total": Gauge(
            "trove_embeddings_total",
            "Total messages with embeddings",
        ),
        "projects_total": Gauge(
            "trove_projects_total",
            "Total distinct projects",
            ["machine"],
        ),
        "messages_by_entrypoint": Gauge(
            "trove_messages_by_entrypoint",
            "Message count by entrypoint",
            ["entrypoint", "machine"],
        ),

        # =====================================================================
        # COST & USAGE METRICS
        # =====================================================================
        "cost_usd_total": Gauge(
            "trove_cost_usd_total",
            "Total cost in USD",
            ["machine"],
        ),
        "usage_weekly_pct": Gauge(
            "trove_usage_weekly_pct",
            "Weekly usage percentage",
            ["machine"],
        ),
        "cache_hit_ratio": Gauge(
            "trove_cache_hit_ratio",
            "Cache hit ratio (cache_read / (input + cache_read + cache_creation))",
            ["model", "machine"],
        ),
        "output_input_ratio": Gauge(
            "trove_output_input_ratio",
            "Ratio of output tokens to input tokens (how much the AI generates vs receives)",
            ["machine"],
        ),
        "tokens_per_session_avg": Gauge(
            "trove_tokens_per_session_avg",
            "Average total tokens per session",
            ["machine"],
        ),

        # =====================================================================
        # FRUSTRATION & CORRECTION SIGNALS
        # =====================================================================
        "corrections_total": Gauge(
            "trove_corrections_total",
            "Total user corrections/pushback",
            ["machine"],
        ),
        "frustration_events_total": Gauge(
            "trove_frustration_events_total",
            "Total frustration events detected",
            ["machine"],
        ),
        "correction_rate": Gauge(
            "trove_correction_rate",
            "Corrections per 100 messages (lower is better)",
            ["machine"],
        ),
        "sessions_with_corrections": Gauge(
            "trove_sessions_with_corrections",
            "Number of sessions containing at least one correction",
            ["machine"],
        ),
        "interruptions_total": Gauge(
            "trove_interruptions_total",
            "Messages containing 'stop', 'hold on', 'wait' -- mid-action interrupts",
            ["machine"],
        ),
        "rejected_suggestions_total": Gauge(
            "trove_rejected_suggestions_total",
            "User rejecting AI suggestions ('no', 'not that', 'wrong approach')",
            ["machine"],
        ),

        # =====================================================================
        # SESSION HEALTH METRICS
        # =====================================================================
        "session_avg_messages": Gauge(
            "trove_session_avg_messages",
            "Average messages per session",
            ["machine"],
        ),
        "sessions_abandoned": Gauge(
            "trove_sessions_abandoned",
            "Sessions with fewer than 5 messages (likely abandoned)",
            ["machine"],
        ),
        "sessions_marathon": Gauge(
            "trove_sessions_marathon",
            "Sessions with 200+ messages (marathon sessions)",
            ["machine"],
        ),
        "session_tool_density_avg": Gauge(
            "trove_session_tool_density_avg",
            "Average tool calls per message across sessions (higher = more execution, less chat)",
            ["machine"],
        ),
        "sessions_high_correction_density": Gauge(
            "trove_sessions_high_correction_density",
            "Sessions where >10% of messages are corrections (problematic sessions)",
            ["machine"],
        ),

        # =====================================================================
        # TOPIC & DIVERSITY METRICS
        # =====================================================================
        "active_projects_7d": Gauge(
            "trove_active_projects_7d",
            "Distinct projects with activity in last 7 days",
            ["machine"],
        ),
        "active_projects_30d": Gauge(
            "trove_active_projects_30d",
            "Distinct projects with activity in last 30 days",
            ["machine"],
        ),
        "project_switches_7d": Gauge(
            "trove_project_switches_7d",
            "Number of project switches in last 7 days (context switching signal)",
            ["machine"],
        ),
        "unique_tools_used_7d": Gauge(
            "trove_unique_tools_used_7d",
            "Distinct tools used in last 7 days",
            ["machine"],
        ),

        # =====================================================================
        # LEARNING & GROWTH SIGNALS
        # =====================================================================
        "questions_total": Gauge(
            "trove_questions_total",
            "User messages containing question marks",
            ["machine"],
        ),
        "commands_total": Gauge(
            "trove_commands_total",
            "User messages that are imperative (no question mark, short)",
            ["machine"],
        ),
        "question_command_ratio": Gauge(
            "trove_question_command_ratio",
            "Ratio of questions to commands (higher = more exploratory)",
            ["machine"],
        ),
        "user_msg_avg_length": Gauge(
            "trove_user_msg_avg_length",
            "Average length of user messages in characters",
            ["machine"],
        ),
        "assistant_msg_avg_length": Gauge(
            "trove_assistant_msg_avg_length",
            "Average length of assistant messages in characters",
            ["machine"],
        ),
        "sessions_with_search": Gauge(
            "trove_sessions_with_search",
            "Sessions where user asked AI to search/look up something",
            ["machine"],
        ),

        # =====================================================================
        # SYNC & INFRASTRUCTURE
        # =====================================================================
        "last_sync_timestamp": Gauge(
            "trove_last_sync_timestamp",
            "Timestamp of last sync",
            ["machine"],
        ),
        "ingest_files_total": Gauge(
            "trove_ingest_files_total",
            "Total JSONL files tracked in ingest state",
            ["machine"],
        ),
        "history_entries_total": Gauge(
            "trove_history_entries_total",
            "Total history.jsonl entries ingested",
        ),
        "archived_sessions_total": Gauge(
            "trove_archived_sessions_total",
            "Sessions recovered from sessions-index.json (conversations deleted by Claude Code)",
        ),

        # =====================================================================
        # ROUTINE METRICS
        # =====================================================================
        "routine_last_run": Gauge(
            "trove_routine_last_run",
            "Timestamp of last routine run",
            ["routine"],
        ),
        "routine_extraction_seconds": Gauge(
            "trove_routine_extraction_seconds",
            "Data extraction time for routine",
            ["routine"],
        ),
        "routine_agent_seconds": Gauge(
            "trove_routine_agent_seconds",
            "Agent execution time for routine",
            ["routine"],
        ),
        "routine_report_length": Gauge(
            "trove_routine_report_length",
            "Report length in characters",
            ["routine"],
        ),
    }


def update_metrics(conn: sqlite3.Connection, metrics: dict) -> None:
    """Query the SQLite DB and update all gauge values."""
    now = int(time.time())
    seven_days_ago = now - 7 * 86400
    thirty_days_ago = now - 30 * 86400

    # =========================================================================
    # VOLUME
    # =========================================================================

    for row in conn.execute(
        "SELECT machine, COUNT(*) AS cnt FROM sessions GROUP BY machine"
    ).fetchall():
        metrics["sessions_total"].labels(machine=row["machine"]).set(row["cnt"])

    for row in conn.execute(
        "SELECT machine, role, COUNT(*) AS cnt FROM messages GROUP BY machine, role"
    ).fetchall():
        metrics["messages_total"].labels(
            machine=row["machine"], role=row["role"] or "unknown"
        ).set(row["cnt"])

    for row in conn.execute(
        """SELECT m.machine, mt.model,
                  SUM(mt.input_tokens) AS inp, SUM(mt.output_tokens) AS out,
                  SUM(mt.cache_creation) AS cc, SUM(mt.cache_read) AS cr
           FROM message_tokens mt JOIN messages m ON mt.message_uuid = m.id
           GROUP BY m.machine, mt.model"""
    ).fetchall():
        machine, model = row["machine"], row["model"] or "unknown"
        for typ, val in [("input", row["inp"]), ("output", row["out"]),
                         ("cache_creation", row["cc"]), ("cache_read", row["cr"])]:
            metrics["tokens_total"].labels(machine=machine, model=model, type=typ).set(val or 0)

    for row in conn.execute(
        """SELECT tc.tool_name, m.machine, COUNT(*) AS cnt
           FROM tool_calls tc JOIN messages m ON tc.message_uuid = m.id
           GROUP BY tc.tool_name, m.machine"""
    ).fetchall():
        metrics["tool_calls_total"].labels(
            tool_name=row["tool_name"], machine=row["machine"]
        ).set(row["cnt"])

    row = conn.execute("SELECT COUNT(*) AS cnt FROM message_embeddings").fetchone()
    metrics["embeddings_total"].set(row["cnt"] or 0)

    for row in conn.execute(
        "SELECT machine, COUNT(DISTINCT project) AS cnt FROM sessions GROUP BY machine"
    ).fetchall():
        metrics["projects_total"].labels(machine=row["machine"]).set(row["cnt"])

    for row in conn.execute(
        """SELECT s.entrypoint, s.machine, SUM(s.message_count) AS cnt
           FROM sessions s WHERE s.entrypoint IS NOT NULL AND s.entrypoint != ''
           GROUP BY s.entrypoint, s.machine"""
    ).fetchall():
        metrics["messages_by_entrypoint"].labels(
            entrypoint=row["entrypoint"], machine=row["machine"]
        ).set(row["cnt"] or 0)

    # =========================================================================
    # COST & USAGE
    # =========================================================================

    for row in conn.execute(
        "SELECT machine, SUM(cost_usd) AS c FROM ccusage_daily GROUP BY machine"
    ).fetchall():
        metrics["cost_usd_total"].labels(machine=row["machine"]).set(row["c"] or 0)

    for row in conn.execute(
        """SELECT machine, weekly_pct FROM usage_limits
           WHERE id IN (SELECT MAX(id) FROM usage_limits GROUP BY machine)"""
    ).fetchall():
        if row["weekly_pct"] is not None:
            metrics["usage_weekly_pct"].labels(machine=row["machine"] or "unknown").set(row["weekly_pct"])

    for row in conn.execute(
        """SELECT mt.model, m.machine,
                  SUM(mt.cache_read) AS cr, SUM(mt.input_tokens) AS inp,
                  SUM(mt.cache_creation) AS cc
           FROM message_tokens mt JOIN messages m ON mt.message_uuid = m.id
           GROUP BY mt.model, m.machine"""
    ).fetchall():
        denom = (row["inp"] or 0) + (row["cr"] or 0) + (row["cc"] or 0)
        ratio = (row["cr"] or 0) / denom if denom > 0 else 0
        metrics["cache_hit_ratio"].labels(model=row["model"] or "unknown", machine=row["machine"]).set(ratio)

    for row in conn.execute(
        """SELECT m.machine,
                  SUM(mt.output_tokens) AS out_tok, SUM(mt.input_tokens) AS in_tok
           FROM message_tokens mt JOIN messages m ON mt.message_uuid = m.id
           GROUP BY m.machine"""
    ).fetchall():
        ratio = (row["out_tok"] or 0) / (row["in_tok"] or 1)
        metrics["output_input_ratio"].labels(machine=row["machine"]).set(round(ratio, 2))

    for row in conn.execute(
        """SELECT s.machine,
                  CAST(SUM(mt.input_tokens + mt.output_tokens + mt.cache_read + mt.cache_creation) AS REAL)
                    / MAX(COUNT(DISTINCT s.id), 1) AS avg_tok
           FROM message_tokens mt
           JOIN messages m ON mt.message_uuid = m.id
           JOIN sessions s ON m.session_id = s.id
           GROUP BY s.machine"""
    ).fetchall():
        metrics["tokens_per_session_avg"].labels(machine=row["machine"]).set(row["avg_tok"] or 0)

    # =========================================================================
    # FRUSTRATION & CORRECTIONS
    # =========================================================================

    # Corrections (broad signal)
    correction_counts = {}
    for row in conn.execute("""
        SELECT s.machine, COUNT(*) AS cnt
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) < 500
          AND (m.content LIKE '%no,%' OR m.content LIKE '%wrong%'
               OR m.content LIKE '%don''t%' OR m.content LIKE '%stop%'
               OR m.content LIKE '%actually%' OR m.content LIKE '%instead%'
               OR m.content LIKE '%that''s not%' OR m.content LIKE '%why did you%')
        GROUP BY s.machine
    """).fetchall():
        metrics["corrections_total"].labels(machine=row["machine"]).set(row["cnt"])
        correction_counts[row["machine"]] = row["cnt"]

    # Frustration (stronger signal)
    for row in conn.execute("""
        SELECT s.machine, COUNT(*) AS cnt
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) < 300
          AND (m.content LIKE '%wrong%' OR m.content LIKE '%ugh%'
               OR m.content LIKE '%just do%' OR m.content LIKE '%come on%'
               OR m.content LIKE '%that''s wrong%' OR m.content LIKE '%how many times%'
               OR m.content LIKE '%sigh%' OR m.content LIKE '%no no%')
        GROUP BY s.machine
    """).fetchall():
        metrics["frustration_events_total"].labels(machine=row["machine"]).set(row["cnt"])

    # Interruptions (stop, hold on, wait)
    for row in conn.execute("""
        SELECT s.machine, COUNT(*) AS cnt
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) < 200
          AND (m.content LIKE 'stop%' OR m.content LIKE 'hold on%'
               OR m.content LIKE 'wait%' OR m.content LIKE 'no stop%'
               OR m.content LIKE 'cancel%')
        GROUP BY s.machine
    """).fetchall():
        metrics["interruptions_total"].labels(machine=row["machine"]).set(row["cnt"])

    # Rejected suggestions
    for row in conn.execute("""
        SELECT s.machine, COUNT(*) AS cnt
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) < 300
          AND (m.content LIKE '%not what I%' OR m.content LIKE '%wrong approach%'
               OR m.content LIKE '%no, I want%' OR m.content LIKE '%that''s not what%'
               OR m.content LIKE '%I didn''t ask%' OR m.content LIKE '%I said%')
        GROUP BY s.machine
    """).fetchall():
        metrics["rejected_suggestions_total"].labels(machine=row["machine"]).set(row["cnt"])

    # Correction rate per 100 messages
    msg_counts = {}
    for row in conn.execute(
        "SELECT machine, COUNT(*) AS cnt FROM messages WHERE role = 'user' GROUP BY machine"
    ).fetchall():
        msg_counts[row["machine"]] = row["cnt"]
    for machine, corr in correction_counts.items():
        total = msg_counts.get(machine, 1)
        metrics["correction_rate"].labels(machine=machine).set(round(corr / total * 100, 2))

    # Sessions with corrections
    for row in conn.execute("""
        SELECT s.machine, COUNT(DISTINCT m.session_id) AS cnt
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) < 500
          AND (m.content LIKE '%no,%' OR m.content LIKE '%wrong%'
               OR m.content LIKE '%don''t%' OR m.content LIKE '%actually%'
               OR m.content LIKE '%that''s not%')
        GROUP BY s.machine
    """).fetchall():
        metrics["sessions_with_corrections"].labels(machine=row["machine"]).set(row["cnt"])

    # =========================================================================
    # SESSION HEALTH
    # =========================================================================

    for row in conn.execute(
        """SELECT machine,
                  AVG(message_count) AS avg_msgs,
                  SUM(CASE WHEN message_count < 5 THEN 1 ELSE 0 END) AS abandoned,
                  SUM(CASE WHEN message_count >= 200 THEN 1 ELSE 0 END) AS marathon,
                  AVG(CASE WHEN message_count > 0
                      THEN CAST(tool_call_count AS REAL) / message_count ELSE 0 END) AS tool_density
           FROM sessions GROUP BY machine"""
    ).fetchall():
        metrics["session_avg_messages"].labels(machine=row["machine"]).set(round(row["avg_msgs"] or 0, 1))
        metrics["sessions_abandoned"].labels(machine=row["machine"]).set(row["abandoned"] or 0)
        metrics["sessions_marathon"].labels(machine=row["machine"]).set(row["marathon"] or 0)
        metrics["session_tool_density_avg"].labels(machine=row["machine"]).set(round(row["tool_density"] or 0, 3))

    # High correction density sessions (>10% corrections)
    for row in conn.execute("""
        SELECT s.machine, COUNT(*) AS cnt FROM (
            SELECT m.session_id, s2.machine,
                   SUM(CASE WHEN m.content LIKE '%no,%' OR m.content LIKE '%wrong%'
                            OR m.content LIKE '%don''t%' OR m.content LIKE '%actually%'
                       THEN 1 ELSE 0 END) AS corrections,
                   COUNT(*) AS total
            FROM messages m JOIN sessions s2 ON m.session_id = s2.id
            WHERE m.role = 'user' AND m.content IS NOT NULL
            GROUP BY m.session_id, s2.machine
            HAVING corrections > 0 AND CAST(corrections AS REAL) / total > 0.10
        ) sub
        JOIN sessions s ON sub.session_id = s.id
        GROUP BY s.machine
    """).fetchall():
        metrics["sessions_high_correction_density"].labels(machine=row["machine"]).set(row["cnt"])

    # =========================================================================
    # TOPIC & DIVERSITY
    # =========================================================================

    for row in conn.execute(
        """SELECT machine, COUNT(DISTINCT project) AS cnt FROM sessions
           WHERE ended_at > ? GROUP BY machine""", (seven_days_ago,)
    ).fetchall():
        metrics["active_projects_7d"].labels(machine=row["machine"]).set(row["cnt"])

    for row in conn.execute(
        """SELECT machine, COUNT(DISTINCT project) AS cnt FROM sessions
           WHERE ended_at > ? GROUP BY machine""", (thirty_days_ago,)
    ).fetchall():
        metrics["active_projects_30d"].labels(machine=row["machine"]).set(row["cnt"])

    # Project switches: count sequential sessions where project changes
    for row in conn.execute("""
        SELECT machine, SUM(switched) AS cnt FROM (
            SELECT machine, project,
                   CASE WHEN project != LAG(project) OVER (PARTITION BY machine ORDER BY started_at)
                        THEN 1 ELSE 0 END AS switched
            FROM sessions WHERE ended_at > ?
        ) GROUP BY machine
    """, (seven_days_ago,)).fetchall():
        metrics["project_switches_7d"].labels(machine=row["machine"]).set(row["cnt"] or 0)

    for row in conn.execute(
        """SELECT m.machine, COUNT(DISTINCT tc.tool_name) AS cnt
           FROM tool_calls tc JOIN messages m ON tc.message_uuid = m.id
           WHERE tc.timestamp > ? GROUP BY m.machine""", (seven_days_ago,)
    ).fetchall():
        metrics["unique_tools_used_7d"].labels(machine=row["machine"]).set(row["cnt"])

    # =========================================================================
    # LEARNING & GROWTH SIGNALS
    # =========================================================================

    for row in conn.execute("""
        SELECT s.machine,
               SUM(CASE WHEN m.content LIKE '%?%' THEN 1 ELSE 0 END) AS questions,
               SUM(CASE WHEN m.content NOT LIKE '%?%' AND length(m.content) < 200 THEN 1 ELSE 0 END) AS commands
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) > 5
          AND m.type != 'history'
        GROUP BY s.machine
    """).fetchall():
        q = row["questions"] or 0
        c = row["commands"] or 1
        metrics["questions_total"].labels(machine=row["machine"]).set(q)
        metrics["commands_total"].labels(machine=row["machine"]).set(c)
        metrics["question_command_ratio"].labels(machine=row["machine"]).set(round(q / c, 3))

    for row in conn.execute("""
        SELECT s.machine, m.role, AVG(length(m.content)) AS avg_len
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.content IS NOT NULL AND m.type != 'history'
        GROUP BY s.machine, m.role
    """).fetchall():
        if row["role"] == "user":
            metrics["user_msg_avg_length"].labels(machine=row["machine"]).set(round(row["avg_len"] or 0, 0))
        elif row["role"] == "assistant":
            metrics["assistant_msg_avg_length"].labels(machine=row["machine"]).set(round(row["avg_len"] or 0, 0))

    for row in conn.execute("""
        SELECT s.machine, COUNT(DISTINCT m.session_id) AS cnt
        FROM messages m JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL
          AND (m.content LIKE '%search%' OR m.content LIKE '%look up%'
               OR m.content LIKE '%find out%' OR m.content LIKE '%google%'
               OR m.content LIKE '%research%')
          AND m.type != 'history'
        GROUP BY s.machine
    """).fetchall():
        metrics["sessions_with_search"].labels(machine=row["machine"]).set(row["cnt"])

    # =========================================================================
    # SYNC & INFRASTRUCTURE
    # =========================================================================

    for row in conn.execute(
        "SELECT machine, MAX(last_modified) AS ts FROM _ingest_state GROUP BY machine"
    ).fetchall():
        if row["ts"]:
            metrics["last_sync_timestamp"].labels(machine=row["machine"]).set(row["ts"])

    for row in conn.execute(
        "SELECT machine, COUNT(*) AS cnt FROM _ingest_state GROUP BY machine"
    ).fetchall():
        metrics["ingest_files_total"].labels(machine=row["machine"]).set(row["cnt"])

    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM messages WHERE type = 'history'"
    ).fetchone()
    metrics["history_entries_total"].set(row["cnt"] or 0)

    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM sessions WHERE kind = 'archived'"
    ).fetchone()
    metrics["archived_sessions_total"].set(row["cnt"] or 0)


def serve_metrics(db_path: str | Path, port: int = 8000, update_interval: int = 60) -> None:
    """Start an HTTP server serving /metrics and refresh from DB periodically."""
    from .db import get_connection

    db_path = Path(db_path)
    metrics = create_metrics()
    start_http_server(port)

    while True:
        conn = get_connection(db_path)
        try:
            update_metrics(conn, metrics)
        finally:
            conn.close()
        time.sleep(update_interval)
