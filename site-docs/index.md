# Trove Sync

Personal knowledge synthesis from AI coding conversations.

## Overview

| Metric | Value |
|--------|-------|
| **Total Messages** | 46,756 |
| **Sessions** | 196 |
| **Machines** | 5 |
| **Tool Calls** | 16,022 |
| **Embeddings** | 12,713 |
| **Corrections Detected** | 393 |
| **Frustration Events** | 93 |

## Snapshots

Holistic analyses of your complete conversation history:

- **[Technical Identity](snapshots/technical-identity.md)** -- Who am I as a technologist? Engineering temperament, knowledge topology, AI collaboration style.
- **[Pain Points](snapshots/pain-points.md)** -- What frustrates me? Recurring struggles, assumption failures, CLAUDE.md recommendations.
- **[Opportunity Space](snapshots/opportunity-space.md)** -- What am I missing? Knowledge gaps, courses, existing solutions, stalled ambitions.
- **[Productivity Profile](snapshots/productivity-profile.md)** -- Where do I waste time? Delegation opportunities, cost analysis, efficiency patterns.
- **[Daily Digest](snapshots/daily-digest.md)** -- What should I know today? Unfinished threads, connections, research leads.

## Run a Snapshot

```bash
# Generate a report via claude
trove routine run technical-identity --agent claude

# Pipe to any agent
trove routine run pain-points --prompt-only | claude -p -

# Rebuild this site after generating reports
trove site build
```
