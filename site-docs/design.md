# trove-sync Design Spec

## Context

AI coding assistants (Claude Code, OpenCode, etc.) store conversations, settings, and usage data locally with zero cross-device sync, search, or analytics capability. For users working across multiple machines (e.g., via SSH/VPN), there's no way to find past conversations, resume sessions from another device, understand usage patterns, or share a working setup with others. This project builds `trove-sync` -- a Python CLI tool that centralizes, indexes, and analyzes AI coding assistant data across machines. V1 targets Claude Code's `~/.claude/` data format, with OpenCode support planned.

## Architecture: Monolithic CLI

A single `trove-sync` Python package installed via `pipx`. SQLite as the sole data store. SSH/rsync for sync. Prometheus metrics endpoint for LGTM integration.

### Project Structure

```
trove-sync/
    pyproject.toml
    .env.example
    config.toml
    src/
        trove_sync/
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
        trove-sync-pull.timer
        trove-sync-pull.service
        trove-sync-metrics.service
    tests/
```

### JSONL Wire Format

This is the source data format that the ingest module must parse.

**File location:** `~/.claude/projects/{encoded-cwd}/{session-uuid}.jsonl`
- Path encoding: `/home/user/repo` → `-home-user-repo` (each `/` becomes `-`)
- Filename stem = session UUID

**Line types** (one JSON object per line):

| type | description | key fields |
|------|-------------|------------|
| `queue-operation` | Internal scheduling, skip during ingest | `operation`, `sessionId` |
| `user` | User message or tool result | `message.role`, `message.content` (string or tool_result array) |
| `assistant` | Model response (may be split across multiple lines) | `message.content` (array of blocks), `message.model`, `message.usage` |
| `attachment` | System metadata (skill listings, plan mode, etc.) | `attachment.type`, `attachment.content` |

**Common fields on every user/assistant/attachment line:**
```json
{
  "uuid": "e279a8fc-...",
  "parentUuid": "53a03a1d-...",
  "sessionId": "83e4747d-...",
  "isSidechain": false,
  "timestamp": "2026-04-09T06:31:59.616Z",
  "entrypoint": "remote",
  "cwd": "/home/user/repo",
  "version": "2.1.97",
  "gitBranch": "main",
  "slug": "frolicking-toasting-horizon"
}
```

Note: `timestamp` is ISO 8601, parsed to Unix epoch seconds during ingest.

**Content block types** (in `message.content` arrays on assistant lines):
- `{"type": "thinking", "thinking": "..."}` -- model reasoning, **exclude from FTS**
- `{"type": "text", "text": "..."}` -- visible response text, **index in FTS**
- `{"type": "tool_use", "name": "Read", "id": "toolu_...", "input": {...}}` -- tool invocation, extract to `tool_calls` table

On user lines, `message.content` can be a plain string or an array with `tool_result` blocks.

**Token usage** (on assistant lines in `message.usage`):
```json
{
  "input_tokens": 3,
  "output_tokens": 196,
  "cache_creation_input_tokens": 19924,
  "cache_read_input_tokens": 0,
  "service_tier": "standard",
  "speed": "standard"
}
```

**Session metadata file:** `~/.claude/sessions/{pid}.json`
```json
{
  "pid": 578,
  "sessionId": "83e4747d-...",
  "cwd": "/home/user/repo",
  "startedAt": 1775716315492,
  "kind": "interactive",
  "entrypoint": "remote"
}
```

**Out of scope for v1:** `~/.claude/backups/`, `~/.claude/plans/`, `~/.claude/session-env/`, `~/.claude/shell-snapshots/`, `~/.claude/skills/`.

### Configuration

**`.env`** (gitignored, per-installation, minimal):
```bash
TROVE_SYNC_SELF=desktop
# TROVE_SYNC_LOKI_URL=http://loki-host:3100
```

**`config.toml`** (checked in as defaults in repo; user's copy lives at `~/.trove-sync/config.toml`, created by `trove-sync init`):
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

[[machines]]
name = "server"
user = "alice"
host = "server.local"

[observability]
metrics_port = 8000

[search]
default_limit = 20
snippet_length = 200
```

**`.env.example`** (checked in, template):
```bash
TROVE_SYNC_SELF=mymachine
# TROVE_SYNC_LOKI_URL=http://loki-host:3100
```

### Data Directory

```
~/.trove-sync/
    config.toml
    .env
    db/trove-sync.db
    ingest/{hostname}/projects/    # rsync'd JSONL from each machine
    ingest/{hostname}/sessions/    # rsync'd session metadata
    profiles/                      # exported profile bundles
```

### SQLite Schema

```sql
-- Core conversation data
CREATE TABLE messages (
    id              TEXT PRIMARY KEY,  -- message UUID from JSONL
    session_id      TEXT NOT NULL,
    parent_uuid     TEXT,
    machine         TEXT NOT NULL,
    project         TEXT,              -- decoded from directory name
    role            TEXT,              -- user, assistant
    content         TEXT,              -- extracted text blocks only (no thinking, no raw JSON)
    type            TEXT,              -- user, assistant, attachment
    timestamp       INTEGER NOT NULL,  -- Unix epoch seconds, parsed from ISO 8601
    git_branch      TEXT,
    cwd             TEXT,
    model           TEXT,
    is_sidechain    BOOLEAN DEFAULT 0,
    request_id      TEXT,              -- groups related assistant chunks
    stop_reason     TEXT               -- from message.stop_reason
);
CREATE INDEX idx_messages_session ON messages(session_id);
CREATE INDEX idx_messages_timestamp ON messages(timestamp);
CREATE INDEX idx_messages_machine ON messages(machine);

CREATE TABLE sessions (
    id              TEXT PRIMARY KEY,  -- session UUID from JSONL filename
    machine         TEXT NOT NULL,
    project         TEXT,
    cwd             TEXT,
    started_at      INTEGER,
    ended_at        INTEGER,
    message_count   INTEGER DEFAULT 0,
    tool_call_count INTEGER DEFAULT 0,
    entrypoint      TEXT,              -- cli, remote, vscode
    git_branch      TEXT,
    model           TEXT,
    version         TEXT,
    slug            TEXT,
    kind            TEXT               -- interactive, etc. (from sessions/{pid}.json)
);
CREATE INDEX idx_sessions_machine ON sessions(machine);
CREATE INDEX idx_sessions_ended ON sessions(ended_at);

-- Tool call tracking
CREATE TABLE tool_calls (
    id              TEXT PRIMARY KEY,  -- tool_use_id from tool_use block
    message_uuid    TEXT NOT NULL REFERENCES messages(id),
    session_id      TEXT NOT NULL,
    tool_name       TEXT NOT NULL,
    input_json      TEXT,              -- JSON string of tool input
    timestamp       INTEGER NOT NULL
);
CREATE INDEX idx_tool_calls_session ON tool_calls(session_id);
CREATE INDEX idx_tool_calls_tool ON tool_calls(tool_name);

-- Per-turn token tracking (from JSONL message.usage)
CREATE TABLE message_tokens (
    message_uuid    TEXT PRIMARY KEY REFERENCES messages(id),
    session_id      TEXT NOT NULL,
    model           TEXT,
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cache_creation  INTEGER,
    cache_read      INTEGER,
    service_tier    TEXT,
    speed           TEXT
);

-- Full-text search (standalone -- simpler, tolerates re-ingest)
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
trove-sync init                          # create ~/.trove-sync/, init DB, prompt for .env
trove-sync pull                          # rsync from all remotes + ingest + ccusage fetch
trove-sync ingest                        # parse local ~/.claude/ into SQLite (no network)
trove-sync search "query"                # FTS5 search
trove-sync search "query" --machine X    # filter by machine
trove-sync search "query" --project X    # filter by project
trove-sync search "query" --after DATE   # filter by date
trove-sync search "query" --role assistant  # filter by role
trove-sync resume                        # list recent sessions with resume commands
trove-sync resume --machine X            # filter
trove-sync resume --search "term"        # find sessions by content
trove-sync stats                         # show usage summary (ccusage-like)
trove-sync stats --weekly                # weekly aggregation
trove-sync stats --monthly               # monthly aggregation
trove-sync stats --limits                # show usage limit history + value analysis
trove-sync profile export NAME           # export settings+plugins+hooks as bundle
trove-sync profile import BUNDLE         # install a profile bundle
trove-sync profile import --dry-run B    # preview changes
trove-sync profile diff BUNDLE           # diff against current setup
trove-sync serve                         # start Prometheus metrics endpoint
trove-sync install-systemd               # install timer + metrics service
trove-sync usage                         # scrape current usage limits, store snapshot
```

### Sync Flow (`trove-sync pull`)

1. For each remote machine in `config.toml` (except self):
   - `rsync -az --append {user}@{host}:{claude_dir}/projects/ ~/.trove-sync/ingest/{name}/projects/`
   - `rsync -az {user}@{host}:{claude_dir}/sessions/ ~/.trove-sync/ingest/{name}/sessions/`
   - `ssh {user}@{host} "npx ccusage daily --json --breakdown --since {last_sync_date}"` -- capture output
2. Ingest local `~/.claude/projects/` and `~/.claude/sessions/` (own machine, no network)
3. Ingest all `~/.trove-sync/ingest/{hostname}/` directories
4. Upsert ccusage JSON into `ccusage_daily` table
5. Scrape usage limits if available, store in `usage_limits`
6. Push sync event log to Loki (if configured)
7. Update Prometheus gauges

### Ingest Logic

1. Walk `~/.claude/projects/` (or `~/.trove-sync/ingest/{hostname}/projects/` for remotes) -- each subdirectory name is an encoded CWD
2. Decode directory name: strip leading `-`, replace remaining `-` with `/` (caveat: ambiguous for paths with real dashes -- store raw encoded name alongside decoded path)
3. Each `.jsonl` file's stem is the session UUID -- use this as `session_id`
4. Check `_ingest_state` for `last_offset` on this file path; seek to offset
5. For each new line:
   - **`queue-operation`**: skip
   - **`attachment`**: skip (future: extract plan_mode, skill_listing metadata)
   - **`user` / `assistant`**:
     - Extract common metadata: `uuid`, `sessionId`, `parentUuid`, `isSidechain`, `timestamp` (parse ISO 8601 → epoch), `cwd`, `gitBranch`, `version`, `entrypoint`, `slug`
     - Parse `message.content`:
       - If string → store as `content`
       - If array → concatenate `text` block `.text` values for `content`; create `tool_calls` rows from `tool_use` blocks; **exclude `thinking` blocks from content**
     - For assistant messages: extract `message.model`, `message.stop_reason`, `message.usage` → insert `message_tokens` row
     - Upsert into `messages` by `uuid` (INSERT OR IGNORE)
     - Insert into `messages_fts` (INSERT OR IGNORE by message_id)
6. Create/update `sessions` row: first message provides `started_at`, `project`, `cwd`, `entrypoint`, `slug`, `gitBranch`, `model`, `version`; last message provides `ended_at`; count messages and tool_calls
7. Optionally read `~/.claude/sessions/{pid}.json` files for `kind` and authoritative `startedAt`
8. Update `_ingest_state` with new byte offset

### Search

- FTS5 `MATCH` query with `snippet()` for context
- Results ranked by BM25 (FTS5 default)
- Grouped by session: show session metadata + top matching snippets
- Filters applied as WHERE clauses on joined messages table
- Output formats: table (default), json, sessions-only

### Session Resume

- Query `sessions` table ordered by `ended_at DESC`
- For each session: show machine, project, branch, slug, last active, message count
- Generate resume command: `claude --resume {session_id}`
- If session is on a different machine: `ssh {user}@{host} -t "claude --resume {session_id}"`

### Profiles

**Export** (`trove-sync profile export NAME`):
- Reads `~/.claude/settings.json` (strips `permissions` block)
- Reads `~/.claude/CLAUDE.md`
- Reads hook configs from `~/.claude/settings.json` hooks section
- Reads `~/.claude/plugins/installed_plugins.json` -- extracts marketplace + plugin name + version (not the code). Skip gracefully if file absent.
- Packages into `NAME.trove-profile.tar.gz` with a `manifest.json`

**Import** (`trove-sync profile import BUNDLE`):
- Extracts bundle, reads manifest
- Merges settings.json (additive, shows conflicts)
- Copies CLAUDE.md (prompts if exists)
- Installs plugins via marketplace references
- Copies hooks
- `--dry-run` shows all changes without applying

### Observability

**Prometheus metrics** (served by `trove-sync serve` on configurable port):
- `trove_sync_sessions_total{machine}` -- gauge
- `trove_sync_messages_total{machine, role}` -- gauge
- `trove_sync_tokens_total{machine, model, type}` -- gauge
- `trove_sync_cost_usd_total{machine}` -- gauge
- `trove_sync_usage_weekly_pct{machine}` -- gauge
- `trove_sync_last_sync_timestamp{machine}` -- gauge
- `trove_sync_session_duration_seconds` -- histogram
- `trove_sync_session_messages` -- histogram
- `trove_sync_tool_calls_total{tool_name, machine}` -- gauge
- `trove_sync_tokens_per_session{model}` -- histogram
- `trove_sync_cache_hit_ratio{model, machine}` -- gauge (cache_read / (input + cache_read))
- `trove_sync_messages_by_entrypoint{entrypoint, machine}` -- gauge

**Loki**: sync events, errors, ingest stats pushed via HTTP POST to `/loki/api/v1/push`.

**Grafana dashboards** (JSON files in `grafana/dashboards/`):
- Usage Overview: daily cost, token breakdown, weekly trend
- Session Analytics: duration distribution, messages/session, tool frequency, peak hours
- Sync Health: last sync per machine, ingest lag
- Plan Value: weekly usage % trend, cost-per-usable-hour, limit change detection

**Integration**: If using Grafana Alloy, add each machine's `:8000` endpoint to the scrape targets.

### Dependencies

```toml
[project]
name = "trove-sync"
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
trove-sync = "trove_sync.cli:main"
```

No heavy frameworks. SQLite via stdlib `sqlite3`. SSH/rsync via subprocess. Click for CLI.

### Systemd Units

**Timer** (`trove-sync-pull.timer`):
```ini
[Unit]
Description=Trove Sync Pull Timer

[Timer]
OnCalendar=*:0/15
Persistent=true

[Install]
WantedBy=timers.target
```

**Pull service** (`trove-sync-pull.service`):
```ini
[Unit]
Description=Trove Sync Pull

[Service]
Type=oneshot
ExecStart=%h/.local/bin/trove-sync pull
Environment=HOME=%h
```

**Metrics service** (`trove-sync-metrics.service`):
```ini
[Unit]
Description=Trove Sync Metrics Server

[Service]
Type=simple
ExecStart=%h/.local/bin/trove-sync serve
Restart=on-failure
Environment=HOME=%h

[Install]
WantedBy=default.target
```

### Build Order

1. **db.py + config.py** -- schema creation, migrations, .env/.toml loading
2. **ingest.py** -- JSONL parsing, message extraction, upsert, FTS5, tool_calls, message_tokens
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

1. `trove-sync init` -- creates ~/.trove-sync/ and DB with correct schema
2. `sqlite3 :memory: < schema.sql` -- all DDL is valid
3. `trove-sync ingest` -- parses local ~/.claude/projects/, verify with `sqlite3 ~/.trove-sync/db/trove-sync.db "SELECT COUNT(*) FROM messages"`
4. `trove-sync search "test"` -- returns results with snippets
5. `trove-sync pull` -- rsyncs from configured remotes, ingests, fetches ccusage
6. `trove-sync resume` -- shows recent sessions with correct resume commands and slugs
7. `trove-sync stats` -- shows usage summary matching ccusage output
8. `trove-sync profile export test` -- creates valid tar.gz bundle
9. `trove-sync profile import --dry-run test.trove-profile.tar.gz` -- shows preview
10. `trove-sync serve` -- curl localhost:8000/metrics returns Prometheus format
11. `trove-sync install-systemd` -- timer and services start successfully
12. Grafana dashboards load and show data from Prometheus/Loki
13. `grep -c entry_point DESIGN.md` returns 0 (all renamed to entrypoint)
