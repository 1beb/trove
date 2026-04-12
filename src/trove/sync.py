"""Pull data from remote machines via SSH/rsync and run ccusage."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trove.config import Config, Machine
from trove.db import get_connection
from trove.ingest import ingest_directory


def _log(msg: str) -> None:
    """Print progress to stderr."""
    print(msg, file=sys.stderr, flush=True)


def _rsync(src: str, dest: Path, *, append: bool = False) -> subprocess.CompletedProcess:
    """Run rsync with standard flags.

    Args:
        src: rsync source (e.g., user@host:/path/)
        dest: local destination directory
        append: if True, use --append for resumable transfers
    """
    dest.mkdir(parents=True, exist_ok=True)
    cmd = ["rsync", "-az"]
    if append:
        cmd.append("--append")
    cmd += [src, str(dest) + "/"]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def _get_last_sync_date(conn, machine: str) -> str:
    """Get the last synced date for a machine from ccusage_daily.

    Returns an ISO date string. Defaults to 30 days ago if no data exists.
    """
    row = conn.execute(
        "SELECT MAX(date) FROM ccusage_daily WHERE machine = ?",
        (machine,),
    ).fetchone()
    if row and row[0]:
        return row[0]
    fallback = datetime.now(timezone.utc) - timedelta(days=30)
    return fallback.strftime("%Y-%m-%d")


def _fetch_ccusage(user: str, host: str, since: str) -> list[dict] | None:
    """Run ccusage on a remote machine via SSH and return parsed JSON.

    Returns None on failure.
    """
    cmd = [
        "ssh", f"{user}@{host}",
        f"npx ccusage daily --json --breakdown --since {since}",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        _log(f"  ccusage failed: {result.stderr.strip()}")
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        _log(f"  ccusage returned invalid JSON")
        return None


def _upsert_ccusage(conn, machine: str, data: dict) -> int:
    """Upsert ccusage JSON data into ccusage_daily table.

    Expected format: {"daily": [{"date": "...", "modelBreakdowns": [...]}]}
    Returns count of rows upserted.
    """
    rows = 0
    daily = data.get("daily", [])
    for entry in daily:
        date = entry.get("date", "")
        if not date:
            continue
        for breakdown in entry.get("modelBreakdowns", []):
            model = breakdown.get("modelName", "")
            input_tokens = breakdown.get("inputTokens", 0)
            output_tokens = breakdown.get("outputTokens", 0)
            cache_creation = breakdown.get("cacheCreationTokens", 0)
            cache_read = breakdown.get("cacheReadTokens", 0)
            total_tokens = input_tokens + output_tokens + cache_creation + cache_read
            cost = breakdown.get("cost", 0.0)

            conn.execute(
                """INSERT OR REPLACE INTO ccusage_daily
                   (date, machine, model, input_tokens, output_tokens,
                    cache_creation, cache_read, total_tokens, cost_usd)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (date, machine, model, input_tokens, output_tokens,
                 cache_creation, cache_read, total_tokens, cost),
            )
            rows += 1
    conn.commit()
    return rows


def _sync_remote_machine(config: Config, machine: Machine, conn) -> dict:
    """Sync a single remote machine: rsync projects/sessions, fetch ccusage.

    Returns a stats dict for this machine.
    """
    claude_dir = machine.claude_dir or config.sync.claude_dir
    remote_prefix = f"{machine.user}@{machine.host}"
    ingest_base = config.ingest_dir / machine.name

    stats = {"projects_rsync": False, "sessions_rsync": False, "ccusage_rows": 0}

    # rsync projects with --append (JSONL files are append-only)
    _log(f"  rsync projects from {machine.name}...")
    projects_dest = ingest_base / "projects"
    result = _rsync(
        f"{remote_prefix}:{claude_dir}/projects/",
        projects_dest,
        append=True,
    )
    if result.returncode == 0:
        stats["projects_rsync"] = True
    else:
        _log(f"  rsync projects failed: {result.stderr.strip()}")

    # rsync sessions (small JSON metadata, no --append needed)
    _log(f"  rsync sessions from {machine.name}...")
    sessions_dest = ingest_base / "sessions"
    result = _rsync(
        f"{remote_prefix}:{claude_dir}/sessions/",
        sessions_dest,
    )
    if result.returncode == 0:
        stats["sessions_rsync"] = True
    else:
        _log(f"  rsync sessions failed: {result.stderr.strip()}")

    # rsync history.jsonl (user prompt log, never pruned by Claude Code)
    _log(f"  rsync history.jsonl from {machine.name}...")
    result = _rsync(
        f"{remote_prefix}:{claude_dir}/history.jsonl",
        ingest_base,
    )
    stats["history_rsync"] = result.returncode == 0

    # Fetch ccusage data
    _log(f"  fetching ccusage from {machine.name}...")
    since = _get_last_sync_date(conn, machine.name)
    ccusage_data = _fetch_ccusage(machine.user, machine.host, since)
    if ccusage_data is not None:
        stats["ccusage_rows"] = _upsert_ccusage(conn, machine.name, ccusage_data)

    return stats


def pull(config: Config) -> dict:
    """Pull data from all machines and ingest into the database.

    Steps:
        1. For each remote machine: rsync projects & sessions, fetch ccusage
        2. Ingest local ~/.claude/ (own machine)
        3. Ingest all synced ingest directories
        4. Return summary

    Returns:
        Summary dict with per-machine stats and totals.
    """
    conn = get_connection(config.db_path)
    summary: dict = {"machines": {}, "ingest": {}}

    # Step 1: Sync remote machines
    for machine in config.remote_machines():
        _log(f"Syncing {machine.name} ({machine.user}@{machine.host})...")
        try:
            stats = _sync_remote_machine(config, machine, conn)
            summary["machines"][machine.name] = stats
        except Exception as exc:
            _log(f"  error syncing {machine.name}: {exc}")
            summary["machines"][machine.name] = {"error": str(exc)}

    # Step 2: Ingest local machine data
    if config.self_name:
        _log(f"Ingesting local data ({config.self_name})...")
        local_projects = config.sync.claude_path / "projects"
        local_sessions = config.sync.claude_path / "sessions"
        local_stats = ingest_directory(
            conn, local_projects, config.self_name,
            sessions_dir=local_sessions,
        )
        summary["ingest"][config.self_name] = local_stats

    # Step 3: Ingest all synced directories
    if config.ingest_dir.exists():
        for machine_dir in sorted(config.ingest_dir.iterdir()):
            if not machine_dir.is_dir():
                continue
            machine_name = machine_dir.name
            _log(f"Ingesting {machine_name}...")
            projects_dir = machine_dir / "projects"
            sessions_dir = machine_dir / "sessions"
            ingest_stats = ingest_directory(
                conn, projects_dir, machine_name,
                sessions_dir=sessions_dir if sessions_dir.exists() else None,
            )
            summary["ingest"][machine_name] = ingest_stats

    conn.close()

    # Log totals
    total_messages = sum(
        s.get("messages", 0) for s in summary["ingest"].values()
    )
    total_files = sum(
        s.get("files", 0) for s in summary["ingest"].values()
    )
    total_ccusage = sum(
        s.get("ccusage_rows", 0)
        for s in summary["machines"].values()
        if isinstance(s, dict) and "ccusage_rows" in s
    )
    _log(
        f"Done: {total_files} files, {total_messages} messages, "
        f"{total_ccusage} ccusage rows"
    )

    return summary
