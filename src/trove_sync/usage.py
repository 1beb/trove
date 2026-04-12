"""ccusage data ingestion and usage statistics."""

from __future__ import annotations

import sqlite3


def ingest_ccusage_json(
    conn: sqlite3.Connection,
    machine: str,
    ccusage_json: dict,
) -> int:
    """Parse ccusage daily JSON output and upsert into ccusage_daily table.

    Expected format::

        {
            "daily": [
                {
                    "date": "2026-04-07",
                    "modelBreakdowns": [
                        {
                            "modelName": "claude-opus-4-6",
                            "inputTokens": 134,
                            "outputTokens": 6254,
                            "cacheCreationTokens": 82551,
                            "cacheReadTokens": 2489265,
                            "cost": 1.92,
                        }
                    ],
                }
            ]
        }

    Returns the number of rows upserted.
    """
    rows_upserted = 0

    for day in ccusage_json.get("daily", []):
        date = day.get("date", "")
        if not date:
            continue

        for breakdown in day.get("modelBreakdowns", []):
            model = breakdown.get("modelName", "")
            input_tokens = breakdown.get("inputTokens", 0)
            output_tokens = breakdown.get("outputTokens", 0)
            cache_creation = breakdown.get("cacheCreationTokens", 0)
            cache_read = breakdown.get("cacheReadTokens", 0)
            cost_usd = breakdown.get("cost", 0.0)
            total_tokens = input_tokens + output_tokens + cache_creation + cache_read

            conn.execute(
                """INSERT OR REPLACE INTO ccusage_daily
                   (date, machine, model, input_tokens, output_tokens,
                    cache_creation, cache_read, total_tokens, cost_usd)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    date, machine, model, input_tokens, output_tokens,
                    cache_creation, cache_read, total_tokens, cost_usd,
                ),
            )
            rows_upserted += 1

    conn.commit()
    return rows_upserted


def get_usage_stats(
    conn: sqlite3.Connection,
    period: str = "daily",
    machine: str | None = None,
    limit: int = 30,
) -> list[dict]:
    """Return aggregated cost and token stats from ccusage_daily.

    Args:
        conn: SQLite connection (with row_factory = sqlite3.Row).
        period: One of "daily", "weekly", "monthly".
        machine: Filter to a specific machine, or None for all.
        limit: Maximum rows to return (most recent first).
    """
    if period == "weekly":
        group_expr = "strftime('%Y-W%W', date)"
    elif period == "monthly":
        group_expr = "strftime('%Y-%m', date)"
    else:
        group_expr = "date"

    where_clause = ""
    params: list = []
    if machine is not None:
        where_clause = "WHERE machine = ?"
        params.append(machine)

    query = f"""
        SELECT
            {group_expr}          AS period,
            SUM(input_tokens)     AS input_tokens,
            SUM(output_tokens)    AS output_tokens,
            SUM(cache_creation)   AS cache_creation,
            SUM(cache_read)       AS cache_read,
            SUM(total_tokens)     AS total_tokens,
            SUM(cost_usd)         AS cost_usd,
            COUNT(DISTINCT model) AS models,
            COUNT(DISTINCT machine) AS machines
        FROM ccusage_daily
        {where_clause}
        GROUP BY {group_expr}
        ORDER BY {group_expr} DESC
        LIMIT ?
    """
    params.append(limit)

    rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_limit_history(
    conn: sqlite3.Connection,
    limit: int = 30,
) -> list[dict]:
    """Return recent usage-limit snapshots from the usage_limits table."""
    rows = conn.execute(
        """SELECT
               id,
               datetime(timestamp, 'unixepoch') AS ts,
               machine,
               plan,
               rate_limit_tier,
               session_pct,
               weekly_pct,
               datetime(weekly_reset_at, 'unixepoch') AS weekly_reset_at
           FROM usage_limits
           ORDER BY timestamp DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def format_stats(stats: list[dict], period: str) -> str:
    """Format usage stats as a fixed-width terminal table.

    Args:
        stats: Rows returned by :func:`get_usage_stats`.
        period: Label for the first column ("daily", "weekly", "monthly").
    """
    if not stats:
        return "No usage data found."

    header_label = {"daily": "Date", "weekly": "Week", "monthly": "Month"}.get(
        period, "Period"
    )

    # Column definitions: (header, key, width, formatter)
    columns = [
        (header_label, "period", 12, str),
        ("Cost ($)", "cost_usd", 10, lambda v: f"{v:.2f}"),
        ("Input", "input_tokens", 12, lambda v: _fmt_num(v)),
        ("Output", "output_tokens", 12, lambda v: _fmt_num(v)),
        ("Cache W", "cache_creation", 12, lambda v: _fmt_num(v)),
        ("Cache R", "cache_read", 14, lambda v: _fmt_num(v)),
        ("Total", "total_tokens", 14, lambda v: _fmt_num(v)),
        ("Models", "models", 7, lambda v: str(int(v))),
    ]

    header = "  ".join(col[0].ljust(col[2]) for col in columns)
    separator = "  ".join("-" * col[2] for col in columns)

    lines = [header, separator]
    for row in stats:
        parts = []
        for _hdr, key, width, fmt in columns:
            val = row.get(key, 0)
            if val is None:
                val = 0
            parts.append(fmt(val).ljust(width))
        lines.append("  ".join(parts))

    return "\n".join(lines)


def _fmt_num(n: int | float) -> str:
    """Format a number with thousands separators."""
    if n is None:
        return "0"
    return f"{int(n):,}"
