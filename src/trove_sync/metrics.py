"""Prometheus metrics endpoint for trove-sync."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from prometheus_client import Gauge, start_http_server


def create_metrics() -> dict:
    """Create and return all Prometheus metric objects."""
    return {
        "sessions_total": Gauge(
            "trove_sync_sessions_total",
            "Total number of sessions",
            ["machine"],
        ),
        "messages_total": Gauge(
            "trove_sync_messages_total",
            "Total number of messages",
            ["machine", "role"],
        ),
        "tokens_total": Gauge(
            "trove_sync_tokens_total",
            "Total number of tokens",
            ["machine", "model", "type"],
        ),
        "cost_usd_total": Gauge(
            "trove_sync_cost_usd_total",
            "Total cost in USD",
            ["machine"],
        ),
        "usage_weekly_pct": Gauge(
            "trove_sync_usage_weekly_pct",
            "Weekly usage percentage",
            ["machine"],
        ),
        "last_sync_timestamp": Gauge(
            "trove_sync_last_sync_timestamp",
            "Timestamp of last sync",
            ["machine"],
        ),
        "tool_calls_total": Gauge(
            "trove_sync_tool_calls_total",
            "Total tool calls by tool name",
            ["tool_name", "machine"],
        ),
        "cache_hit_ratio": Gauge(
            "trove_sync_cache_hit_ratio",
            "Cache hit ratio (cache_read / (input + cache_read + cache_creation))",
            ["model", "machine"],
        ),
        "messages_by_entrypoint": Gauge(
            "trove_sync_messages_by_entrypoint",
            "Message count by entrypoint",
            ["entrypoint", "machine"],
        ),
    }


def update_metrics(conn: sqlite3.Connection, metrics: dict) -> None:
    """Query the SQLite DB and update all gauge values."""
    # Sessions per machine
    rows = conn.execute(
        "SELECT machine, COUNT(*) AS cnt FROM sessions GROUP BY machine"
    ).fetchall()
    for row in rows:
        metrics["sessions_total"].labels(machine=row["machine"]).set(row["cnt"])

    # Messages per machine and role
    rows = conn.execute(
        "SELECT machine, role, COUNT(*) AS cnt FROM messages GROUP BY machine, role"
    ).fetchall()
    for row in rows:
        metrics["messages_total"].labels(
            machine=row["machine"], role=row["role"] or "unknown"
        ).set(row["cnt"])

    # Tokens per machine, model, type
    rows = conn.execute(
        """SELECT m.machine, mt.model,
                  SUM(mt.input_tokens) AS input_tok,
                  SUM(mt.output_tokens) AS output_tok,
                  SUM(mt.cache_creation) AS cache_creation_tok,
                  SUM(mt.cache_read) AS cache_read_tok
           FROM message_tokens mt
           JOIN messages m ON mt.message_uuid = m.id
           GROUP BY m.machine, mt.model"""
    ).fetchall()
    for row in rows:
        machine = row["machine"]
        model = row["model"] or "unknown"
        metrics["tokens_total"].labels(machine=machine, model=model, type="input").set(
            row["input_tok"] or 0
        )
        metrics["tokens_total"].labels(machine=machine, model=model, type="output").set(
            row["output_tok"] or 0
        )
        metrics["tokens_total"].labels(
            machine=machine, model=model, type="cache_creation"
        ).set(row["cache_creation_tok"] or 0)
        metrics["tokens_total"].labels(
            machine=machine, model=model, type="cache_read"
        ).set(row["cache_read_tok"] or 0)

    # Cost per machine
    rows = conn.execute(
        "SELECT machine, SUM(cost_usd) AS total_cost FROM ccusage_daily GROUP BY machine"
    ).fetchall()
    for row in rows:
        metrics["cost_usd_total"].labels(machine=row["machine"]).set(
            row["total_cost"] or 0.0
        )

    # Weekly usage percentage (latest per machine)
    rows = conn.execute(
        """SELECT machine, weekly_pct
           FROM usage_limits
           WHERE id IN (
               SELECT MAX(id) FROM usage_limits GROUP BY machine
           )"""
    ).fetchall()
    for row in rows:
        if row["weekly_pct"] is not None:
            metrics["usage_weekly_pct"].labels(machine=row["machine"] or "unknown").set(
                row["weekly_pct"]
            )

    # Last sync timestamp per machine (most recent ingest modification time)
    rows = conn.execute(
        "SELECT machine, MAX(last_modified) AS last_ts FROM _ingest_state GROUP BY machine"
    ).fetchall()
    for row in rows:
        if row["last_ts"] is not None:
            metrics["last_sync_timestamp"].labels(machine=row["machine"]).set(
                row["last_ts"]
            )

    # Tool calls per tool_name and machine
    rows = conn.execute(
        """SELECT tc.tool_name, m.machine, COUNT(*) AS cnt
           FROM tool_calls tc
           JOIN messages m ON tc.message_uuid = m.id
           GROUP BY tc.tool_name, m.machine"""
    ).fetchall()
    for row in rows:
        metrics["tool_calls_total"].labels(
            tool_name=row["tool_name"], machine=row["machine"]
        ).set(row["cnt"])

    # Cache hit ratio per model and machine
    rows = conn.execute(
        """SELECT mt.model, m.machine,
                  SUM(mt.cache_read) AS total_cache_read,
                  SUM(mt.input_tokens) AS total_input,
                  SUM(mt.cache_creation) AS total_cache_creation
           FROM message_tokens mt
           JOIN messages m ON mt.message_uuid = m.id
           GROUP BY mt.model, m.machine"""
    ).fetchall()
    for row in rows:
        total_input = (row["total_input"] or 0)
        total_cache_read = (row["total_cache_read"] or 0)
        total_cache_creation = (row["total_cache_creation"] or 0)
        denominator = total_input + total_cache_read + total_cache_creation
        ratio = total_cache_read / denominator if denominator > 0 else 0.0
        metrics["cache_hit_ratio"].labels(
            model=row["model"] or "unknown", machine=row["machine"]
        ).set(ratio)

    # Messages by entrypoint
    rows = conn.execute(
        """SELECT s.entrypoint, s.machine, SUM(s.message_count) AS cnt
           FROM sessions s
           WHERE s.entrypoint IS NOT NULL AND s.entrypoint != ''
           GROUP BY s.entrypoint, s.machine"""
    ).fetchall()
    for row in rows:
        metrics["messages_by_entrypoint"].labels(
            entrypoint=row["entrypoint"], machine=row["machine"]
        ).set(row["cnt"] or 0)


def serve_metrics(db_path: str | Path, port: int = 8000, update_interval: int = 60) -> None:
    """Start an HTTP server serving /metrics and refresh from DB periodically.

    This function blocks forever, updating metrics every *update_interval* seconds.
    """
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
