# trove

Your AI coding conversations are a treasure trove of knowledge -- decisions made, problems solved, corrections given, patterns discovered. Trove captures, indexes, and synthesizes all of it across every machine you work on.

Trove pulls conversation data from multiple machines via SSH/rsync, indexes it in SQLite with full-text and semantic search, runs meta-cognition routines that analyze your work patterns, and exposes Prometheus metrics for Grafana dashboards. V1 targets Claude Code's `~/.claude/` data format, with OpenCode support planned.

## What Can Trove Do?

### Search & Discovery
- **"What did I do last week?"** -- `trove search "rsync" --after 2026-04-01`
- **"Find that conversation where I set up Whisper"** -- `trove semantic "whisper TTS setup on rstudio"`
- **"Which projects have I worked on?"** -- `trove resume --limit 50`
- **"What tools do I use most?"** -- check the Prometheus metrics or `trove stats`

### Cross-Device Continuity
- **"Continue where I left off"** -- `trove resume` shows exact `claude --resume` commands, including SSH commands for sessions on other machines
- **"Sync my conversations"** -- `trove pull` rsyncs conversations from all your machines into one searchable database
- **"What was I doing on my laptop?"** -- `trove search "docker" --machine laptop`

### Self-Knowledge
- **"What kind of engineer am I?"** -- `trove routine run technical-identity` produces a personality profile from your conversation data
- **"What frustrates me about AI?"** -- `trove routine run pain-points` categorizes every correction and frustration event
- **"What am I missing?"** -- `trove routine run opportunity-space` identifies knowledge gaps with specific courses and resources
- **"Am I productive?"** -- `trove routine run productivity-profile` analyzes token waste, boilerplate ratio, and automation opportunities
- **"What should I learn from a completely different field?"** -- `trove routine run cross-disciplinary` suggests ideas from outside your expertise bubble
- **"What should I know today?"** -- `trove routine run daily-digest` summarizes yesterday, surfaces connections, suggests next steps

### Configuration Sharing
- **"Share my Claude setup"** -- `trove profile export mysetup` bundles settings, plugins, and hooks into a portable archive
- **"Use someone else's setup"** -- `trove profile import colleague.trove-profile.tar.gz`
- **"What would change?"** -- `trove profile diff their-setup.trove-profile.tar.gz`

### Observability
- **"How much am I spending?"** -- `trove stats --weekly` shows cost breakdown per model
- **"Grafana dashboards"** -- `trove serve` exposes 15+ Prometheus metrics (sessions, tokens, tool calls, cache ratio, frustration events)
- **"What happened during sync?"** -- Loki log push for every sync event

### Recovery & Preservation
- **"Claude Code silently deletes conversations after 30 days"** -- Trove syncs them into SQLite before that happens
- **"I lost 165 sessions"** -- `trove ingest-history` recovers sessions-index.json metadata and history.jsonl prompts
- **"Never lose a conversation again"** -- set `cleanupPeriodDays: 99999` in `~/.claude/settings.json` and run `trove pull` on a cron

### Topic Clustering
- **"What topics do my conversations cover?"** -- `trove clusters` groups conversations by semantic similarity
- **"Find conversations similar to this one"** -- `trove semantic "fraud detection pipeline"` finds related work across all machines

## Install

```bash
pipx install .
# or for development
python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev,embeddings]"
```

## Quick Start

```bash
# Initialize (creates ~/.trove/ with config and database)
trove init

# Edit config to add your machines
$EDITOR ~/.trove/config.toml

# Ingest local Claude Code data
trove ingest

# Recover older conversations deleted by Claude Code's 30-day cleanup
trove ingest-history

# Search your conversations
trove search "docker compose"
trove search "authentication" --role assistant --after 2026-01-01

# Semantic search (requires Ollama with embedding model)
trove embed --ollama http://your-ollama-host:11434
trove semantic "how did I configure the sync daemon"

# See recent sessions with resume commands
trove resume

# Pull from all configured remote machines
trove pull

# Run a meta-cognition routine
trove routine list
trove routine run technical-identity --agent claude

# View usage stats
trove stats
trove stats --weekly
```

## Configuration

After `trove init`, edit `~/.trove/config.toml`:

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

[embeddings]
ollama_url = "http://localhost:11434"
model = "qwen3-embedding:0.6b-fp16"

[observability]
metrics_port = 8000

[search]
default_limit = 20
snippet_length = 200
```

And `~/.trove/.env` for machine-specific settings:

```bash
TROVE_SELF=desktop
# TROVE_LOKI_URL=http://loki-host:3100
```

## Routines

Meta-cognition snapshots that analyze your complete conversation history:

| Routine | What it produces |
|---------|-----------------|
| `technical-identity` | Engineering temperament, knowledge topology, AI collaboration style, personality traits |
| `pain-points` | Frustration categories, recurring struggles, CLAUDE.md recommendations |
| `opportunity-space` | Knowledge gaps, Coursera/edX courses, existing solutions, stalled ambitions |
| `productivity-profile` | Delegation opportunities, cost analysis, boilerplate vs creative ratio |
| `daily-digest` | Yesterday's summary, unfinished threads, connections, today's suggestion |
| `cross-disciplinary` | Ideas from adjacent fields, distant fields, humanities, 30-day experiments |

```bash
# List all routines
trove routine list

# Run via claude
trove routine run pain-points --agent claude

# Pipe to any agent
trove routine run opportunity-space --prompt-only | claude -p -

# Preview the data extraction without running an agent
trove routine run technical-identity --dry-run
```

## Architecture

- **Python 3.11+** with Click CLI
- **SQLite** with FTS5 for full-text search, WAL mode
- **Qwen3-Embedding-0.6B** via Ollama for semantic search and clustering
- **rsync** over SSH for incremental sync (append-only JSONL)
- **prometheus-client** for metrics
- **mkdocs-material** for report site

Data directory: `~/.trove/`
Database: `~/.trove/db/trove.db`

## License

MIT
