# Routines

Agentic analysis routines that query the trove SQLite DB, synthesize findings (optionally via LLM), produce markdown reports, and push metrics.

## Implemented (as snapshots)

These 5 are implemented in `src/trove/routines/snapshots.py` and runnable via `trove routine run <name>`:

| # | Name | CLI key | Description |
|---|------|---------|-------------|
| 34 | Personality Assessment | `technical-identity` | Analyze writing style, decision patterns, knowledge topology, AI collaboration style |
| 35 | Frustration Tracker | `pain-points` | Catalog frustration events, recurring struggles, assumption failures, CLAUDE.md rules |
| 33 | Solution Landscape | `opportunity-space` | Knowledge gaps, existing solutions, stalled ambitions, cross-pollination |
| 30 | Opportunity Cost | `productivity-profile` | CLAUDE.md rules, delegation opportunities, cost analysis, efficiency patterns |
| 36 | Daily Digest | `daily-digest` | Morning briefing with connections, unfinished threads, suggestions |

## Not Yet Implemented

| # | Name | Key question | Approach |
|---|------|-------------|----------|
| 14 | Recurring Struggles | "What Keeps Tripping Me Up?" | Find topics that produce corrections every time |
| 15 | Learning Velocity | "Am I Actually Getting Better?" | Measure session efficiency improvement per domain |
| 16 | Decision Fatigue Detection | "When Do I Make Bad Calls?" | Correlate error rate with time of day, session length |
| 17 | Delegation Patterns | "What Should I Stop Doing Myself?" | Find low-skill repetitive tasks to automate |
| 18 | Influence Mapping | "Who/What Shapes My Thinking?" | Track tool/framework/approach adoption patterns |
| 19 | Ambition vs Execution Gap | "What Do I Dream About But Never Build?" | Find discussed-but-never-started topics |
| 20 | Communication Patterns | "How Do I Explain Things?" | Analyze problem description style and efficiency |
| 21 | Energy/Motivation Mapping | "What Energizes Me?" | Identify topics producing longest, most engaged sessions |
| 22 | Architecture Smell Detection | "Am I Building the Same Thing Twice?" | Find duplicate patterns across projects |
| 23 | Expertise Decay | "What Am I Forgetting?" | Track topics you've stopped engaging with |
| 24 | Assumption Audit | "What Am I Taking for Granted?" | Find instances where user stated wrong facts |
| 25 | Collaboration Fingerprint | "How Do I Work With AI?" | Quantify interaction style (commands vs questions, override rate) |
| 26 | Context Switching Cost | "How Fragmented Is My Work?" | Measure project switches, abandoned sessions |
| 27 | Vocabulary Evolution | "How Is My Technical Language Changing?" | Track new terms adopted over time |
| 28 | Teaching Moments | "What Have I Learned That's Worth Sharing?" | Find confused-to-confident deep dives |
| 29 | Emotional Trajectory | "When Am I Frustrated?" | Map frustration to topics, time, session length |
| 31 | Mentorship Extraction | "What Would I Tell Junior Me?" | Synthesize corrections into engineering principles |
| 32 | Serendipity Engine | "Connect Things I Haven't Connected" | Find unexpected cross-domain links |

## Notes

- Routines 33-36 are partially covered by the existing 5 snapshots but could be split into standalone focused routines
- Several routines share base queries from `routines/base.py` (corrections, frustrations, topics, sessions, tools)
- New routines will need additional base queries for time-series analysis (learning velocity, decision fatigue, expertise decay, vocabulary evolution)
- All routines follow the same pattern: DB query -> prompt construction -> LLM synthesis -> markdown report + metrics
