# claude-sync Design Spec

## Context

Claude Code stores conversations, settings, and usage data locally in `~/.claude/` with zero cross-device sync, search, or analytics capability. For users working across multiple machines (e.g., via Tailscale), there's no way to find past conversations, resume sessions from another device, understand usage patterns, or share a working setup with others. This project builds `claude-sync` -- a Python CLI tool that centralizes, indexes, and analyzes Claude Code data across machines.

## Architecture: Monolithic CLI

A single `claude-sync` Python package installed via `pipx`. SQLite as the sole data store. SSH/rsync for sync. Prometheus metrics endpoint for LGTM integration.

### Project Structure

```
claude-sync/
    pyproject.toml
    .env.example
    config.toml
    src/
        claude_sync/
            __init__.py
            cli.py              # Click CLI entrypoint
            config.py           # .env + config.toml loading
            db.py               # SQLite schema, migrations, connection
            ingest.py           # JSONL parser, message extraction, upsert
            sync.py             # SSH/rsync pull from remotes
            search.py           # FTS5 search interface
            sessions.py         # Session listing, resume commands
            profiles.py         # Export/import profile bundles
            usage.py            # ccusage ingestion, usage limit scraping
            metrics.py          # Prometheus metrics endpoint
            loki.py             # Log push to Loki
    grafana/
        dashboards/
            usage-overview.json
            session-analytics.json
            sync-health.json
            plan-value.json
    systemd/
        claude-sync-pull.timer
        claude-sync-pull.service
        claude-sync-metrics.service
    tests/
```

### Configuration

**`.env`** (gitignored, per-installation, minimal):
```bash
CLAUDE_SYNC_SELF=primary
CLAUDE_SYNC_LOKI_URL=http://cubibox:3100
```

**`config.toml`** (checked in as defaults in repo; user's copy lives at `~/.claude-sync/config.toml`, created by `claude-sync init`):
```toml
[sync]
interval_minutes = 15
history_file = true
claude_dir = "~/.claude"

[[machines]]
name = "primary"
user = "b"
host = "primary"

[[machines]]
name = "ygfw16"
user = "b"
host = "ygfw16"

[[machines]]
name = "ygxps"
user = "b"
host = "ygxps"

[observability]
metrics_port = 8000

[search]
default_limit = 20
snippet_length = 200
```

**`.env.example`** (checked in, template):
```bash
CLAUDE_SYNC_SELF=mymachine
# CLAUDE_SYNC_LOKI_URL=http://loki-host:3100
```

### Data Directory

```
~/.claude-sync/
    db/claude-sync.db
    ingest/{hostname}/       # rsync'd JSONL from each machine
    profiles/                # exported profile bundles
```

### SQLite Schema

```sql
-- Core conversation data
CREATE TABLE messages (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL,
    parent_uuid     TEXT,
    machine         TEXT NOT NULL,
    project         TEXT,
    role            TEXT,
    content         TEXT,
    type            TEXT,
    timestamp       INTEGER NOT NULL,
    git_branch      TEXT,
    cwd             TEXT,
    model           TEXT,
    is_sidechain    BOOLEAN DEFAULT 0
);

CREATE TABLE sessions (
    id              TEXT PRIMARY KEY,
    machine         TEXT NOT NULL,
    project         TEXT,
    cwd             TEXT,
    started_at      INTEGER,
    ended_at        INTEGER,
    message_count   INTEGER DEFAULT 0,
    tool_call_count INTEGER DEFAULT 0,
    entry_point     TEXT,
    git_branch      TEXT,
    model           TEXT,
    version         TEXT
);

-- Full-text search (standalone, not external-content -- simpler, tolerates re-ingest)
CREATE VIRTUAL TABLE messages_fts USING fts5(
    message_id UNINDEXED,
    session_id UNINDEXED,
    machine UNINDEXED,
    project UNINDEXED,
    role UNINDEXED,
    content,
    tokenize='porter unicode61'
);
-- Populated during ingest alongside messages table (INSERT OR IGNORE by message_id)

-- Future: embeddings (schema ready, table empty until model plugged in)
CREATE TABLE message_embeddings (
    message_id  TEXT PRIMARY KEY REFERENCES messages(id),
    embedding   BLOB,
    model       TEXT,
    created_at  INTEGER
);

-- ccusage data ingested per machine
CREATE TABLE ccusage_daily (
    date            TEXT,
    machine         TEXT,
    model           TEXT,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cache_creation  INTEGER,
    cache_read      INTEGER,
    total_tokens    INTEGER,
    cost_usd        REAL,
    PRIMARY KEY (date, machine, model)
);

-- Usage limit snapshots (scraped from /usage or API)
CREATE TABLE usage_limits (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       INTEGER NOT NULL,
    machine         TEXT,
    plan            TEXT,
    rate_limit_tier TEXT,
    session_pct     REAL,
    weekly_pct      REAL,
    weekly_reset_at INTEGER,
    raw_json        TEXT
);

-- Ingest bookkeeping (byte offset per file to avoid re-parsing)
CREATE TABLE _ingest_state (
    file_path       TEXT PRIMARY KEY,
    last_offset     INTEGER DEFAULT 0,
    last_modified   INTEGER,
    machine         TEXT
);

-- Useful views
CREATE VIEW usage_summary AS
SELECT
    date,
    SUM(cost_usd) as total_cost,
    SUM(total_tokens) as total_tokens,
    SUM(input_tokens) as total_input,
    SUM(output_tokens) as total_output,
    GROUP_CONCAT(DISTINCT machine) as machines_active
FROM ccusage_daily
GROUP BY date;

CREATE VIEW weekly_value AS
SELECT
    date(timestamp, 'unixepoch') as date,
    plan,
    rate_limit_tier,
    weekly_pct,
    (SELECT total_cost FROM usage_summary u 
     WHERE u.date = date(l.timestamp, 'unixepoch')) as daily_spend
FROM usage_limits l
ORDER BY timestamp;
```

### CLI Commands

```
claude-sync init                          # create ~/.claude-sync/, init DB, prompt for .env
claude-sync pull                          # rsync from all remotes + ingest + ccusage fetch
claude-sync ingest                        # parse local ~/.claude/ into SQLite (no network)
claude-sync search "query"                # FTS5 search
claude-sync search "query" --machine X    # filter by machine
claude-sync search "query" --project X    # filter by project
claude-sync search "query" --after DATE   # filter by date
claude-sync search "query" --role assistant  # filter by role
claude-sync resume                        # list recent sessions with resume commands
claude-sync resume --machine X            # filter
claude-sync resume --search "term"        # find sessions by content
claude-sync stats                         # show usage summary (ccusage-like)
claude-sync stats --weekly                # weekly aggregation
claude-sync stats --monthly               # monthly aggregation
claude-sync stats --limits                # show usage limit history + value analysis
claude-sync profile export NAME           # export settings+plugins+hooks as bundle
claude-sync profile import BUNDLE         # install a profile bundle
claude-sync profile import --dry-run B    # preview changes
claude-sync profile diff BUNDLE           # diff against current setup
claude-sync serve                         # start Prometheus metrics endpoint
claude-sync install-systemd               # install timer + metrics service
claude-sync usage                         # scrape current usage limits, store snapshot
```

### Sync Flow (`claude-sync pull`)

1. For each remote machine in `config.toml`:
   - `rsync -az --append {user}@{host}:{claude_dir}/projects/ ~/.claude-sync/ingest/{name}/`
   - `rsync -az {user}@{host}:{claude_dir}/history.jsonl ~/.claude-sync/ingest/{name}/history.jsonl`
   - `ssh {user}@{host} "npx ccusage daily --json --breakdown --since {last_sync_date}"` -- capture output
2. Ingest local `~/.claude/projects/` (own machine, no network)
3. Ingest all `~/.claude-sync/ingest/{hostname}/` directories
4. Upsert ccusage JSON into `ccusage_daily` table
5. Scrape usage limits if available, store in `usage_limits`
6. Push sync event log to Loki (if configured)
7. Update Prometheus gauges

### Ingest Logic

- Walk JSONL files, check `_ingest_state` for last byte offset
- Seek to offset, read new lines only
- Parse each JSON line: extract message UUID, session ID, role, content, timestamp, etc.
- First message in a session creates/updates the `sessions` row
- Upsert into `messages` by UUID (idempotent)
- Update FTS5 index via trigger
- Update `_ingest_state` with new offset

### Search

- FTS5 `MATCH` query with `snippet()` for context
- Results ranked by BM25 (FTS5 default)
- Grouped by session: show session metadata + top matching snippets
- Filters applied as WHERE clauses on joined messages table
- Output formats: table (default), json, sessions-only

### Session Resume

- Query `sessions` table ordered by `ended_at DESC`
- For each session: show machine, project, branch, last active, message count
- Generate resume command: `claude --resume {session_id}`
- If session is on a different machine: `ssh {user}@{host} -t "claude --resume {session_id}"`

### Profiles

**Export** (`claude-sync profile export NAME`):
- Reads `~/.claude/settings.json` (strips `permissions` block)
- Reads `~/.claude/CLAUDE.md`
- Reads hook configs from `~/.claude/settings.json` hooks section
- Reads `~/.claude/plugins/installed_plugins.json` -- extracts marketplace + plugin name + version (not the code)
- Packages into `NAME.claude-profile.tar.gz` with a `manifest.json`

**Import** (`claude-sync profile import BUNDLE`):
- Extracts bundle, reads manifest
- Merges settings.json (additive, shows conflicts)
- Copies CLAUDE.md (prompts if exists)
- Installs plugins via marketplace references
- Copies hooks
- `--dry-run` shows all changes without applying

### Observability

**Prometheus metrics** (served by `claude-sync serve` on configurable port):
- `claude_sync_sessions_total{machine}` -- gauge
- `claude_sync_messages_total{machine, role}` -- gauge
- `claude_sync_tokens_total{machine, model, type}` -- gauge
- `claude_sync_cost_usd_total{machine}` -- gauge
- `claude_sync_usage_weekly_pct{machine}` -- gauge
- `claude_sync_last_sync_timestamp{machine}` -- gauge
- `claude_sync_session_duration_seconds` -- histogram
- `claude_sync_session_messages` -- histogram

**Loki**: sync events, errors, ingest stats pushed via HTTP POST to `/loki/api/v1/push`.

**Grafana dashboards** (JSON files in `grafana/dashboards/`):
- Usage Overview: daily cost, token breakdown, weekly trend
- Session Analytics: duration distribution, messages/session, tool frequency, peak hours
- Sync Health: last sync per machine, ingest lag
- Plan Value: weekly usage % trend, cost-per-usable-hour, limit change detection

**Integration**: Alloy on cubibox already scrapes `:8000` targets. New machines added to alloy-config.alloy scrape targets.

### Dependencies

```toml
[project]
name = "claude-sync"
requires-python = ">=3.11"

[project.dependencies]
click = ">=8.0"
python-dotenv = ">=1.0"
# tomllib is stdlib in 3.11+ -- no external dep needed
prometheus-client = ">=0.20"
requests = ">=2.31"       # for Loki push + usage limit scraping

[project.optional-dependencies]
dev = ["pytest", "pytest-cov", "ruff"]

[project.scripts]
claude-sync = "claude_sync.cli:main"
```

No heavy frameworks. SQLite via stdlib `sqlite3`. SSH/rsync via subprocess. Click for CLI.

### Systemd Units

**Timer** (`claude-sync-pull.timer`):
```ini
[Unit]
Description=Claude Sync Pull Timer

[Timer]
OnCalendar=*:0/15
Persistent=true

[Install]
WantedBy=timers.target
```

**Pull service** (`claude-sync-pull.service`):
```ini
[Unit]
Description=Claude Sync Pull

[Service]
Type=oneshot
ExecStart=%h/.local/bin/claude-sync pull
Environment=HOME=%h
```

**Metrics service** (`claude-sync-metrics.service`):
```ini
[Unit]
Description=Claude Sync Metrics Server

[Service]
Type=simple
ExecStart=%h/.local/bin/claude-sync serve
Restart=on-failure
Environment=HOME=%h

[Install]
WantedBy=default.target
```

### Build Order

1. **db.py + config.py** -- schema creation, migrations, .env/.toml loading
2. **ingest.py** -- JSONL parsing, message extraction, upsert, FTS5
3. **sync.py** -- rsync subprocess, ccusage fetch, orchestration
4. **search.py** -- FTS5 query interface
5. **sessions.py** -- resume listing
6. **usage.py** -- ccusage ingestion, usage limit scraping (TBD: reverse-engineer /usage)
7. **profiles.py** -- export/import
8. **metrics.py + loki.py** -- observability
9. **cli.py** -- Click commands wiring everything together
10. **systemd/ + grafana/** -- deployment artifacts
11. **tests/** -- unit tests for ingest, search, profiles

### Verification

1. `claude-sync init` -- creates ~/.claude-sync/ and DB with correct schema
2. `claude-sync ingest` -- parses local ~/.claude/projects/, verify with `sqlite3 ~/.claude-sync/db/claude-sync.db "SELECT COUNT(*) FROM messages"`
3. `claude-sync search "test"` -- returns results with snippets
4. `claude-sync pull` -- rsyncs from configured remotes, ingests, fetches ccusage
5. `claude-sync resume` -- shows recent sessions with correct resume commands
6. `claude-sync stats` -- shows usage summary matching ccusage output
7. `claude-sync profile export test` -- creates valid tar.gz bundle
8. `claude-sync profile import --dry-run test.claude-profile.tar.gz` -- shows preview
9. `claude-sync serve` -- curl localhost:8000/metrics returns Prometheus format
10. `claude-sync install-systemd` -- timer and services start successfully
11. Grafana dashboards load and show data from Prometheus/Loki
