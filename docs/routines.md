# Routines

Agentic analysis routines that query the trove SQLite DB, synthesize findings via LLM, produce markdown reports, and push metrics.

## Implemented (as snapshots)

These 6 are implemented in `src/trove/routines/snapshots.py` and runnable via `trove routine run <name>`:

| # | Name | CLI key | Description |
|---|------|---------|-------------|
| 1 | Feedback Extraction | `pain-points` | Scan for corrections, generate CLAUDE.md rules per project |
| 2 | Interest Profiling | `daily-digest` | Cluster topics, surface connections, suggest next steps |
| 3 | Knowledge Gap Detection | `opportunity-space` | Map skill topology, find courses/resources for gaps |
| 4 | Productivity Profile | `productivity-profile` | Delegation, cost analysis, boilerplate ratio, automation targets |
| 5 | Technical Identity | `technical-identity` | Personality assessment, knowledge topology, AI collaboration style |
| 6 | Cross-Disciplinary Horizons | `cross-disciplinary` | Ideas from outside your expertise: adjacent/distant fields, humanities |

## Designed, Not Yet Implemented

### Decision & Error Analysis

| # | Name | Key question | Metrics |
|---|------|-------------|---------|
| 3 | Decision Audit | "Where did I go wrong?" | `routine_poor_decisions_found`, `routine_reverts_detected` |
| 9 | Prompt Refinement | "What prompts work best?" | `routine_prompt_styles_analyzed`, `routine_optimal_patterns` |
| 10 | Regression Detection | "Did an update break something?" | `routine_version_error_correlation`, `routine_degraded_versions` |
| 16 | Decision Fatigue Detection | "When do I make bad calls?" | `routine_error_rate_by_hour`, `routine_fatigue_threshold_minutes` |
| 24 | Assumption Audit | "What am I taking for granted?" | `routine_assumptions_challenged`, `routine_corrections_received` |

### Learning & Growth

| # | Name | Key question | Metrics |
|---|------|-------------|---------|
| 11 | Knowledge Gap Detection | "What am I missing?" | `routine_gaps_identified`, `routine_adjacent_skills` |
| 12 | Conceptual Blind Spots | "What mental models am I missing?" | `routine_blind_spots_found`, `routine_models_suggested` |
| 13 | Question Pattern Analysis | "How do I think?" | `routine_how_pct`, `routine_why_pct`, `routine_fix_pct` |
| 15 | Learning Velocity | "Am I actually getting better?" | `routine_improving_topics`, `routine_stagnant_topics` |
| 23 | Expertise Decay | "What am I forgetting?" | `routine_decaying_topics_count`, `routine_topic_last_seen_days` |
| 27 | Vocabulary Evolution | "How is my technical language changing?" | `routine_new_terms_monthly`, `routine_vocabulary_size` |

### Workflow & Productivity

| # | Name | Key question | Metrics |
|---|------|-------------|---------|
| 4 | Workflow Templates | "How did I do this last time?" | `routine_templates_surfaced`, `routine_pattern_matches` |
| 5 | Cost Optimization | "Where am I burning tokens?" | `routine_wasteful_sessions`, `routine_estimated_savings` |
| 6 | Tool Usage Evolution | "How is my tool usage changing?" | `routine_tool_adoption_rate`, `routine_tool_abandonment_rate` |
| 8 | Session Continuity | "What's unfinished?" | `routine_abandoned_sessions`, `routine_deferred_todos` |
| 17 | Delegation Patterns | "What should I stop doing myself?" | `routine_automatable_tasks`, `routine_repetition_count` |
| 22 | Architecture Smell Detection | "Am I building the same thing twice?" | `routine_duplicate_patterns_found`, `routine_reuse_opportunities` |
| 26 | Context Switching Cost | "How fragmented is my work?" | `routine_project_switches_daily`, `routine_fragmentation_score` |
| 30 | Opportunity Cost | "What could I be doing instead?" | `routine_high_leverage_pct`, `routine_boilerplate_hours` |

### Self-Knowledge & Personality

| # | Name | Key question | Metrics |
|---|------|-------------|---------|
| 7 | Knowledge Graph | "What do I know?" | `routine_entities_extracted`, `routine_connections_found` |
| 18 | Influence Mapping | "Who/what shapes my thinking?" | `routine_frameworks_adopted`, `routine_ecosystem_concentration` |
| 19 | Ambition vs Execution Gap | "What do I dream about but never build?" | `routine_stalled_ambitions`, `routine_follow_through_rate` |
| 20 | Communication Patterns | "How do I explain things?" | `routine_context_ratio`, `routine_mid_explanation_changes` |
| 21 | Energy/Motivation Mapping | "What energizes me?" | `routine_engagement_score_by_topic`, `routine_terse_session_topics` |
| 25 | Collaboration Fingerprint | "How do I work with AI?" | `routine_command_question_ratio`, `routine_override_rate` |
| 29 | Emotional Trajectory | "When am I frustrated?" | `routine_frustration_events`, `routine_avg_patience_minutes` |
| 34 | Personality Assessment | "Who am I as a technologist?" | `routine_assessment_confidence`, `routine_traits_identified` |

### Synthesis & Connection

| # | Name | Key question | Metrics |
|---|------|-------------|---------|
| 28 | Teaching Moments | "What have I learned that's worth sharing?" | `routine_teaching_moments_found`, `routine_deep_dive_sessions` |
| 31 | Mentorship Extraction | "What would I tell junior me?" | `routine_principles_extracted`, `routine_principles_updated` |
| 32 | Serendipity Engine | "Connect things I haven't connected" | `routine_connections_found`, `routine_cross_pollinations` |
| 33 | Solution Landscape | "Who's already solving this?" | `routine_solutions_found`, `routine_reinvention_rate` |
| 35 | Frustration Tracker | "What makes me angry at AI?" | `routine_frustration_by_cause`, `routine_frustration_by_model` |
| 36 | Daily Digest | "What should I know today?" | `routine_connections_surfaced`, `routine_todos_found` |

## Architecture

All routines follow the same pattern:

1. **Extract**: Query SQLite DB via `routines/base.py` functions
2. **Build prompt**: Construct a ~30-40KB prompt with real data baked in
3. **Synthesize**: Run via `claude -p`, `opencode`, or any agent
4. **Report**: Save markdown to `~/.trove/reports/`
5. **Metrics**: Push to Prometheus and log to Loki

```bash
# Run a routine
trove routine run <name> --agent claude

# Pipe to any agent
trove routine run <name> --prompt-only | claude -p -

# Preview data extraction without running agent
trove routine run <name> --dry-run

# Run all implemented routines
trove routine all --agent claude
```

## Adding New Routines

1. Add a `snapshot_<name>` function to `src/trove/routines/snapshots.py`
2. Register it in the `SNAPSHOTS` dict at the bottom of that file
3. Add a description to `list_snapshots()` in `src/trove/routines/runner.py`
4. If new DB queries are needed, add them to `src/trove/routines/base.py`
