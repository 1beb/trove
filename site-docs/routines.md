# Routines

Meta-cognition snapshots that analyze your complete conversation history. Each routine extracts data from SQLite, builds a prompt with evidence, runs it through an LLM agent with web search for verification, and produces a markdown report.

**All routines also receive pre-computed cross-cutting insights** -- patterns detected automatically from your raw data (correction clustering, temporal coincidences, tool adoption drift, frustration predictors, etc.) that the LLM integrates into its analysis.

## Available Routines

### Self-Knowledge

| Routine | Command | What it produces |
|---------|---------|-----------------|
| Technical Identity | `trove routine run technical-identity` | Engineering temperament, knowledge topology, personality traits |
| Collaboration Fingerprint | `trove routine run collaboration-fingerprint` | How you interact with AI: archetype, trust, feedback style, optimal config |
| Energy Map | `trove routine run energy-map` | What energizes vs drains you, flow state indicators, career signal |

### Learning & Growth

| Routine | Command | What it produces |
|---------|---------|-----------------|
| Opportunity Space | `trove routine run opportunity-space` | Knowledge gaps, Coursera/edX courses, stalled ambitions |
| Cross-Disciplinary | `trove routine run cross-disciplinary` | Ideas from adjacent fields, distant fields, humanities, 30-day experiments |
| Knowledge Graph | `trove routine run knowledge-graph` | Entity extraction, relationship map, missing connections |
| Mentorship | `trove routine run mentorship` | 10 commandments, toolkit wisdom, letter from your future self |

### Problem Solving

| Routine | Command | What it produces |
|---------|---------|-----------------|
| Pain Points | `trove routine run pain-points` | Frustration categories, recurring struggles, CLAUDE.md recommendations |
| Decision Audit | `trove routine run decision-audit` | Worst decisions, anti-patterns, hidden costs, decision rules |
| Solution Landscape | `trove routine run solution-landscape` | Existing repos, papers, products solving your problems (web-verified) |

### Productivity

| Routine | Command | What it produces |
|---------|---------|-----------------|
| Productivity Profile | `trove routine run productivity-profile` | Delegation opportunities, cost analysis, boilerplate vs creative ratio |
| Unfinished Business | `trove routine run unfinished-business` | Deferred tasks, abandoned projects, priority stack |
| Daily Digest | `trove routine run daily-digest` | Yesterday's summary, connections, today's suggestion |

### Discovery

| Routine | Command | What it produces |
|---------|---------|-----------------|
| Serendipity | `trove routine run serendipity` | Unexpected connections between projects, meta-patterns, collision experiments |
| Insights | `trove insights` | Raw pre-computed patterns (no LLM needed) |

## Usage

```bash
# List all routines
trove routine list

# Run a routine via claude (recommended -- enables web search)
trove routine run solution-landscape --agent claude

# Run via opencode
trove routine run mentorship --agent opencode

# Preview the data extraction + prompt
trove routine run energy-map --dry-run

# Just output the prompt (pipe to any agent)
trove routine run serendipity --prompt-only | claude -p -

# Run all routines
trove routine all --agent claude

# View raw insights (no LLM)
trove insights
trove insights --format json
```

## How Routines Work

```
┌─────────────┐     ┌──────────────┐     ┌───────────────┐     ┌──────────────┐
│  SQLite DB   │────>│  Data Extract │────>│  Connections   │────>│  LLM Prompt  │
│  46K+ msgs   │     │  + base.py    │     │  Engine (10    │     │  (30-50KB    │
│  196 sessions│     │  queries      │     │  detectors)    │     │  of evidence)│
└─────────────┘     └──────────────┘     └───────────────┘     └──────┬───────┘
                                                                       │
                                                                       v
                                                              ┌────────────────┐
                                                              │  claude -p /    │
                                                              │  opencode       │
                                                              │  (web search    │
                                                              │   for verify)   │
                                                              └────────┬───────┘
                                                                       │
                                                          ┌────────────┴────────────┐
                                                          │                         │
                                                          v                         v
                                                   ┌─────────────┐          ┌──────────────┐
                                                   │  Markdown    │          │  Prometheus   │
                                                   │  Report      │          │  Metrics      │
                                                   │  ~/.trove/   │          │  + Loki Logs  │
                                                   │  reports/    │          │               │
                                                   └─────────────┘          └──────────────┘
```
