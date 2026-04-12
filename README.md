# trove-sync

Centralize, index, and analyze AI coding assistant data across machines.

trove-sync pulls conversation data from multiple machines via SSH/rsync, indexes it in SQLite with full-text search, and exposes Prometheus metrics for Grafana dashboards. V1 targets Claude Code's `~/.claude/` data format, with OpenCode support planned.

## Features

- **Sync** conversations across machines via SSH/rsync (append-only, incremental)
- **Search** all conversations with FTS5 full-text search, filters, and snippet highlighting
- **Resume** sessions from any machine with the exact command to continue
- **Track usage** via ccusage integration (tokens, cost, model breakdown)
- **Export/import profiles** (settings, plugins, hooks) as shareable bundles
- **Prometheus metrics** for sessions, tokens, tool calls, cache hit ratio, and more
- **Loki log push** for sync events and errors
- **Grafana dashboards** for usage overview, session analytics, sync health, and plan value tracking

## Install

```bash
pipx install .
# or for development
python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
```

## Quick Start

```bash
# Initialize (creates ~/.trove-sync/ with config and database)
trove-sync init

# Edit config to add your machines
$EDITOR ~/.trove-sync/config.toml

# Ingest local Claude Code data
trove-sync ingest

# Search your conversations
trove-sync search "docker compose"
trove-sync search "authentication" --role assistant --after 2026-01-01

# See recent sessions with resume commands
trove-sync resume

# Pull from all configured remote machines
trove-sync pull

# View usage stats
trove-sync stats
trove-sync stats --weekly
```

## Configuration

After `trove-sync init`, edit `~/.trove-sync/config.toml`:

```toml
[sync]
interval_minutes = 15
claude_dir = "~/.claude"

[[machines]]
name = "desktop"
user = "alice"
host = "desktop.local"

[[machines]]
name = "laptop"
user = "alice"
host = "laptop.local"

[observability]
metrics_port = 8000

[search]
default_limit = 20
snippet_length = 200
```

And `~/.trove-sync/.env` for machine-specific settings:

```bash
TROVE_SYNC_SELF=desktop
# TROVE_SYNC_LOKI_URL=http://loki-host:3100
```

## Commands

| Command | Description |
|---------|-------------|
| `trove-sync init` | Create ~/.trove-sync/, database, and config |
| `trove-sync ingest` | Parse local ~/.claude/ into SQLite |
| `trove-sync pull` | Rsync from all remotes + ingest + fetch ccusage |
| `trove-sync search "query"` | Full-text search with filters |
| `trove-sync resume` | List recent sessions with resume commands |
| `trove-sync stats` | Usage summary (daily/weekly/monthly) |
| `trove-sync profile export NAME` | Export settings/plugins/hooks as a bundle |
| `trove-sync profile import BUNDLE` | Import a profile bundle |
| `trove-sync serve` | Start Prometheus metrics endpoint |
| `trove-sync install-systemd` | Install systemd timer + service |

## Search Examples

```bash
# Basic search
trove-sync search "database migration"

# Filter by machine, project, role, date
trove-sync search "rsync" --machine laptop --role assistant
trove-sync search "bug fix" --project myapp --after 2026-03-01

# Output as JSON
trove-sync search "docker" --format json

# Just session IDs
trove-sync search "authentication" --format sessions
```

## Profiles

Share your Claude Code setup with others:

```bash
# Export your settings, plugins, and hooks
trove-sync profile export mysetup

# Preview what importing would change
trove-sync profile import --dry-run mysetup.trove-profile.tar.gz

# Import
trove-sync profile import mysetup.trove-profile.tar.gz

# Show diff
trove-sync profile diff mysetup.trove-profile.tar.gz
```

Profiles include settings.json (minus permissions), CLAUDE.md, hooks, and plugin references. Permissions and credentials are never exported.

## Observability

trove-sync exposes Prometheus metrics on a configurable port:

```bash
trove-sync serve              # default :8000
trove-sync serve --port 9090  # custom port
```

Metrics include:
- `trove_sync_sessions_total{machine}`
- `trove_sync_messages_total{machine, role}`
- `trove_sync_tokens_total{machine, model, type}`
- `trove_sync_tool_calls_total{tool_name, machine}`
- `trove_sync_cache_hit_ratio{model, machine}`
- `trove_sync_cost_usd_total{machine}`

### Automated Sync

```bash
# Install systemd timer (runs every 15 min) + metrics service
trove-sync install-systemd
systemctl --user daemon-reload
systemctl --user enable --now trove-sync-pull.timer
systemctl --user enable --now trove-sync-metrics.service
```

## Architecture

- **Python 3.11+** with Click CLI
- **SQLite** with FTS5 for full-text search, WAL mode
- **rsync** over SSH for incremental sync (append-only JSONL)
- **prometheus-client** for metrics
- **requests** for Loki log push

Data directory: `~/.trove-sync/`
Database: `~/.trove-sync/db/trove-sync.db`

## License

MIT
