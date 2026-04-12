"""CLI entrypoint for trove."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from .config import TROVE_DIR, load_config
from .db import get_connection, init_db


@click.group()
@click.pass_context
def main(ctx: click.Context) -> None:
    """trove: Centralize, index, and analyze AI coding assistant data."""
    ctx.ensure_object(dict)


@main.command()
def init() -> None:
    """Initialize trove: create directories, database, and config."""
    config_dir = TROVE_DIR
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "db").mkdir(exist_ok=True)
    (config_dir / "ingest").mkdir(exist_ok=True)
    (config_dir / "profiles").mkdir(exist_ok=True)

    # Copy default config if not exists
    toml_dest = config_dir / "config.toml"
    if not toml_dest.exists():
        default_toml = Path(__file__).parent.parent.parent / "config.toml"
        if default_toml.exists():
            toml_dest.write_text(default_toml.read_text())
            click.echo(f"Created {toml_dest}")
        else:
            toml_dest.write_text(
                '[sync]\ninterval_minutes = 15\nclaude_dir = "~/.claude"\n\n'
                "[observability]\nmetrics_port = 8000\n\n"
                "[search]\ndefault_limit = 20\nsnippet_length = 200\n"
            )
            click.echo(f"Created {toml_dest} with defaults")

    # Create .env if not exists
    env_dest = config_dir / ".env"
    if not env_dest.exists():
        import socket

        hostname = socket.gethostname()
        env_dest.write_text(f"TROVE_SELF={hostname}\n")
        click.echo(f"Created {env_dest} (self={hostname})")

    # Init database
    cfg = load_config(config_dir)
    conn = init_db(cfg.db_path)
    conn.close()
    click.echo(f"Database initialized at {cfg.db_path}")
    click.echo("\nEdit ~/.trove/config.toml to add your machines.")


@main.command()
def ingest() -> None:
    """Ingest local Claude Code data into SQLite."""
    from .ingest import ingest_directory

    cfg = load_config()
    conn = init_db(cfg.db_path)

    projects_dir = cfg.sync.claude_path / "projects"
    sessions_dir = cfg.sync.claude_path / "sessions"

    click.echo(f"Ingesting from {projects_dir}...")
    stats = ingest_directory(conn, projects_dir, cfg.self_name or "local", sessions_dir)
    conn.close()

    click.echo(
        f"Done: {stats['messages']} messages, {stats['tool_calls']} tool calls, "
        f"{stats['tokens']} token records, {stats['files']} files"
    )


@main.command("ingest-history")
def ingest_history() -> None:
    """Ingest history.jsonl and sessions-index.json from all machines.

    Recovers metadata from conversations that Claude Code's 30-day
    cleanup deleted. Ingests from local machine and all synced remotes.
    """
    from .history import ingest_all_history

    cfg = load_config()
    conn = init_db(cfg.db_path)

    total = {"history_entries": 0, "sessions_indexed": 0}

    # Local machine
    click.echo(f"Ingesting history from local ({cfg.self_name or 'local'})...")
    stats = ingest_all_history(conn, cfg.sync.claude_path, cfg.self_name or "local")
    total["history_entries"] += stats["history_entries"]
    total["sessions_indexed"] += stats["sessions_indexed"]
    click.echo(f"  {stats['history_entries']} history entries, {stats['sessions_indexed']} archived sessions")

    # Synced remotes
    if cfg.ingest_dir.exists():
        for machine_dir in sorted(cfg.ingest_dir.iterdir()):
            if not machine_dir.is_dir():
                continue
            machine_name = machine_dir.name
            # history.jsonl is at the root of the synced dir
            remote_claude = machine_dir
            # But we need to check if projects/ is a subdir (our rsync layout)
            # history.jsonl would need to be synced separately
            history_path = machine_dir / "history.jsonl"
            if history_path.exists():
                from .history import ingest_history_jsonl
                count = ingest_history_jsonl(conn, history_path, machine_name)
                total["history_entries"] += count
                click.echo(f"  {machine_name}: {count} history entries")

            # sessions-index.json files are inside projects/*/
            projects_dir = machine_dir / "projects"
            if projects_dir.exists():
                from .history import ingest_sessions_index
                for project_dir in projects_dir.iterdir():
                    if not project_dir.is_dir():
                        continue
                    index_path = project_dir / "sessions-index.json"
                    if index_path.exists():
                        count = ingest_sessions_index(conn, index_path, machine_name)
                        total["sessions_indexed"] += count

    conn.close()
    click.echo(
        f"\nDone: {total['history_entries']} history entries, "
        f"{total['sessions_indexed']} archived sessions recovered"
    )


@main.command()
def pull() -> None:
    """Pull data from all remote machines and ingest."""
    from .sync import pull as do_pull

    cfg = load_config()
    summary = do_pull(cfg)

    for machine, stats in summary.get("machines", {}).items():
        if "error" in stats:
            click.echo(f"  {machine}: ERROR - {stats['error']}", err=True)
        else:
            click.echo(
                f"  {machine}: rsync={'ok' if stats.get('projects_rsync') else 'fail'}, "
                f"ccusage={stats.get('ccusage_rows', 0)} rows"
            )

    for machine, stats in summary.get("ingest", {}).items():
        click.echo(
            f"  {machine}: {stats.get('messages', 0)} messages, "
            f"{stats.get('tool_calls', 0)} tool calls"
        )


@main.command()
@click.argument("query")
@click.option("--machine", "-m", help="Filter by machine name")
@click.option("--project", "-p", help="Filter by project path")
@click.option("--role", "-r", help="Filter by role (user/assistant)")
@click.option("--after", help="Filter after date (YYYY-MM-DD)")
@click.option("--before", help="Filter before date (YYYY-MM-DD)")
@click.option("--limit", "-l", default=None, type=int, help="Max results")
@click.option("--format", "fmt", type=click.Choice(["table", "json", "sessions"]), default="table")
def search(
    query: str,
    machine: str | None,
    project: str | None,
    role: str | None,
    after: str | None,
    before: str | None,
    limit: int | None,
    fmt: str,
) -> None:
    """Search conversations using full-text search."""
    from .search import format_results, search as do_search

    cfg = load_config()
    conn = get_connection(cfg.db_path)

    results = do_search(
        conn,
        query,
        machine=machine,
        project=project,
        role=role,
        after=after,
        before=before,
        limit=limit or cfg.search.default_limit,
    )
    conn.close()

    if fmt == "json":
        click.echo(json.dumps(results, indent=2))
    else:
        click.echo(format_results(results, fmt))


@main.command()
@click.option("--machine", "-m", help="Filter by machine name")
@click.option("--search", "search_term", help="Filter by content")
@click.option("--limit", "-l", default=10, type=int, help="Max sessions to show")
def resume(machine: str | None, search_term: str | None, limit: int) -> None:
    """List recent sessions with resume commands."""
    from .sessions import format_resume, list_sessions

    cfg = load_config()
    conn = get_connection(cfg.db_path)

    sessions = list_sessions(conn, machine=machine, limit=limit, search_term=search_term)
    conn.close()

    if not sessions:
        click.echo("No sessions found.")
        return

    click.echo(format_resume(sessions, cfg.self_name, cfg.machines))


@main.command()
@click.option("--weekly", is_flag=True, help="Weekly aggregation")
@click.option("--monthly", is_flag=True, help="Monthly aggregation")
@click.option("--limits", is_flag=True, help="Show usage limit history")
@click.option("--machine", "-m", help="Filter by machine name")
@click.option("--limit", "-l", default=30, type=int)
def stats(weekly: bool, monthly: bool, limits: bool, machine: str | None, limit: int) -> None:
    """Show usage statistics."""
    from .usage import format_stats, get_limit_history, get_usage_stats

    cfg = load_config()
    conn = get_connection(cfg.db_path)

    if limits:
        history = get_limit_history(conn, limit=limit)
        conn.close()
        if not history:
            click.echo("No usage limit data. Run 'trove usage' to capture a snapshot.")
            return
        for entry in history:
            click.echo(
                f"  {entry['date']}  plan={entry['plan']}  "
                f"weekly={entry['weekly_pct']:.1f}%  tier={entry['rate_limit_tier']}"
            )
        return

    period = "monthly" if monthly else "weekly" if weekly else "daily"
    data = get_usage_stats(conn, period=period, machine=machine, limit=limit)
    conn.close()

    if not data:
        click.echo("No usage data. Run 'trove pull' to fetch ccusage data.")
        return

    click.echo(format_stats(data, period))


@main.group()
def profile() -> None:
    """Manage configuration profiles."""


@profile.command("export")
@click.argument("name")
@click.option("--output", "-o", type=click.Path(), help="Output directory")
def profile_export(name: str, output: str | None) -> None:
    """Export current settings/plugins/hooks as a profile bundle."""
    from .profiles import export_profile

    cfg = load_config()
    output_dir = Path(output) if output else cfg.trove_dir / "profiles"
    path = export_profile(name, output_dir=output_dir)
    click.echo(f"Profile exported to {path}")


@profile.command("import")
@click.argument("bundle", type=click.Path(exists=True))
@click.option("--dry-run", is_flag=True, help="Preview changes without applying")
def profile_import(bundle: str, dry_run: bool) -> None:
    """Import a profile bundle."""
    from .profiles import import_profile

    result = import_profile(Path(bundle), dry_run=dry_run)

    if dry_run:
        click.echo("Dry run - changes that would be made:")
        for key, changes in result.items():
            if changes:
                click.echo(f"\n  {key}:")
                if isinstance(changes, list):
                    for c in changes:
                        click.echo(f"    - {c}")
                elif isinstance(changes, dict):
                    for k, v in changes.items():
                        click.echo(f"    {k}: {v}")
    else:
        click.echo("Profile imported.")
        for key, changes in result.items():
            if changes:
                click.echo(f"  {key}: {changes}")


@profile.command("diff")
@click.argument("bundle", type=click.Path(exists=True))
def profile_diff(bundle: str) -> None:
    """Show differences between a profile bundle and current setup."""
    from .profiles import diff_profile

    click.echo(diff_profile(Path(bundle)))


@main.command()
@click.option("--model", default=None, help="Ollama model name")
@click.option("--ollama", "ollama_url", default=None, help="Ollama API URL")
@click.option("--limit", "-l", default=None, type=int, help="Max messages to embed")
def embed(model: str | None, ollama_url: str | None, limit: int | None) -> None:
    """Generate embeddings for messages via Ollama."""
    from .embed import DEFAULT_MODEL, DEFAULT_OLLAMA_URL, embed_messages

    cfg = load_config()
    conn = init_db(cfg.db_path)

    model = model or DEFAULT_MODEL
    ollama_url = ollama_url or DEFAULT_OLLAMA_URL

    click.echo(f"Embedding with {model} via {ollama_url}...")
    stats = embed_messages(conn, model=model, ollama_url=ollama_url, limit=limit)
    conn.close()

    if "error" in stats:
        click.echo(f"Error: {stats['error']}", err=True)
        return

    click.echo(
        f"Done: {stats['embedded']}/{stats['total']} embedded, "
        f"{stats['failed']} failed, {stats['seconds']}s "
        f"({stats.get('dims', '?')}d vectors)"
    )


@main.command()
@click.argument("query")
@click.option("--model", default=None, help="Ollama model name")
@click.option("--ollama", "ollama_url", default=None, help="Ollama API URL")
@click.option("--machine", "-m", help="Filter by machine name")
@click.option("--project", "-p", help="Filter by project path")
@click.option("--role", "-r", help="Filter by role (user/assistant)")
@click.option("--limit", "-l", default=10, type=int, help="Max results")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def semantic(
    query: str,
    model: str | None,
    ollama_url: str | None,
    machine: str | None,
    project: str | None,
    role: str | None,
    limit: int,
    fmt: str,
) -> None:
    """Semantic search using embeddings (requires 'trove embed' first)."""
    from .embed import DEFAULT_MODEL, DEFAULT_OLLAMA_URL, semantic_search
    from .search import format_results

    cfg = load_config()
    conn = get_connection(cfg.db_path)

    model = model or DEFAULT_MODEL
    ollama_url = ollama_url or DEFAULT_OLLAMA_URL

    results = semantic_search(
        conn, query, model=model, ollama_url=ollama_url,
        machine=machine, project=project, role=role, limit=limit,
    )
    conn.close()

    if not results:
        click.echo("No results. Run 'trove embed' first, or check Ollama is running.")
        return

    if fmt == "json":
        click.echo(json.dumps(results, indent=2))
    else:
        click.echo(format_results(results, "table"))


@main.command()
@click.option("--clusters", "-n", default=10, type=int, help="Number of clusters")
@click.option("--min-size", default=3, type=int, help="Min messages per cluster")
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
def clusters(clusters: int, min_size: int, fmt: str) -> None:
    """Cluster conversations by topic using embeddings."""
    from .embed import cluster_messages

    cfg = load_config()
    conn = get_connection(cfg.db_path)

    result = cluster_messages(conn, n_clusters=clusters, min_cluster_size=min_size)
    conn.close()

    if not result:
        click.echo("No clusters. Run 'trove embed' first.")
        return

    if result and "error" in result[0]:
        click.echo(f"Error: {result[0]['error']}", err=True)
        return

    if fmt == "json":
        click.echo(json.dumps(result, indent=2))
        return

    for c in result:
        click.echo(f"\n--- {c['label']} ({c['size']} messages, {c['sessions']} sessions) ---")
        for rep in c["representative"]:
            role = rep["role"]
            snippet = rep["snippet"].replace("\n", " ").strip()
            click.echo(f"  [{role}] {snippet}")


@main.command()
@click.option("--format", "fmt", type=click.Choice(["table", "json"]), default="table")
@click.option("--limit", "-l", default=20, type=int, help="Max insights")
def insights(fmt: str, limit: int) -> None:
    """Detect cross-cutting patterns and surprising connections in your data."""
    from .routines.connections import detect_all, format_insights

    cfg = load_config()
    conn = get_connection(cfg.db_path)
    results = detect_all(conn)[:limit]
    conn.close()

    if not results:
        click.echo("No insights detected. Run 'trove pull' and 'trove ingest' first.")
        return

    if fmt == "json":
        click.echo(json.dumps(results, indent=2))
    else:
        click.echo(format_insights(results))


@main.command()
def usage() -> None:
    """Capture a usage limit snapshot."""
    click.echo("Usage limit scraping is not yet implemented.")
    click.echo("This will be developed after reverse-engineering the /usage API.")


@main.command()
@click.option("--port", "-p", default=None, type=int, help="Port to serve on")
def serve(port: int | None) -> None:
    """Start Prometheus metrics endpoint."""
    from .metrics import serve_metrics

    cfg = load_config()
    serve_port = port or cfg.observability.metrics_port
    click.echo(f"Serving metrics on :{serve_port}")
    serve_metrics(cfg.db_path, port=serve_port)


@main.group()
def routine() -> None:
    """Run meta-cognition routines and snapshots."""


@routine.command("list")
def routine_list() -> None:
    """List available snapshots."""
    from .routines.runner import list_snapshots

    for s in list_snapshots():
        click.echo(f"  {s['name']:<25} {s['description']}")


@routine.command("run")
@click.argument("name")
@click.option("--agent", default="claude", help="Agent to use: claude, opencode, or binary path")
@click.option("--dry-run", is_flag=True, help="Print prompt without running agent")
@click.option("--prompt-only", is_flag=True, help="Output just the prompt (for piping)")
def routine_run(name: str, agent: str, dry_run: bool, prompt_only: bool) -> None:
    """Run a snapshot routine."""
    from .routines.runner import run_snapshot

    if prompt_only:
        # Just extract data and print the prompt
        result = run_snapshot(name, dry_run=True)
        click.echo(result.report)
        return

    result = run_snapshot(name, agent=agent, dry_run=dry_run)

    if dry_run:
        click.echo(f"--- Prompt for '{name}' ({len(result.report)} chars) ---")
        click.echo(result.report)
        click.echo(f"\n--- Metrics ---")
        for k, v in result.metrics.items():
            click.echo(f"  {k}: {v}")
    else:
        click.echo(result.report)
        click.echo(f"\n--- Metrics ---", err=True)
        for k, v in result.metrics.items():
            click.echo(f"  {k}: {v}", err=True)


@routine.command("all")
@click.option("--agent", default="claude", help="Agent to use")
@click.option("--dry-run", is_flag=True, help="Print prompts without running")
def routine_all(agent: str, dry_run: bool) -> None:
    """Run all snapshot routines."""
    from .routines.runner import list_snapshots, run_snapshot

    for s in list_snapshots():
        click.echo(f"\n{'=' * 60}", err=True)
        click.echo(f"Running: {s['name']}", err=True)
        click.echo(f"{'=' * 60}", err=True)

        result = run_snapshot(s["name"], agent=agent, dry_run=dry_run)

        if dry_run:
            click.echo(f"  Metrics: {result.metrics}")
        else:
            for k, v in result.metrics.items():
                click.echo(f"  {k}: {v}", err=True)


@main.command("install-systemd")
def install_systemd() -> None:
    """Install systemd timer and service units."""
    systemd_dir = Path.home() / ".config" / "systemd" / "user"
    systemd_dir.mkdir(parents=True, exist_ok=True)

    source_dir = Path(__file__).parent.parent.parent / "systemd"
    if not source_dir.exists():
        click.echo(f"Systemd unit files not found at {source_dir}", err=True)
        sys.exit(1)

    for unit_file in source_dir.glob("trove-*"):
        dest = systemd_dir / unit_file.name
        dest.write_text(unit_file.read_text())
        click.echo(f"Installed {dest}")

    click.echo("\nRun these commands to enable:")
    click.echo("  systemctl --user daemon-reload")
    click.echo("  systemctl --user enable --now trove-pull.timer")
    click.echo("  systemctl --user enable --now trove-metrics.service")


if __name__ == "__main__":
    main()
