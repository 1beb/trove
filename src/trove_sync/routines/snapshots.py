"""Snapshot generators: extract data from DB and build prompts for LLM synthesis.

Each snapshot function returns a dict with:
  - "prompt": the full prompt to send to claude -p or opencode
  - "data_summary": key stats for metrics
  - "output_path": where the report should be saved
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import REPORTS_DIR
from .base import (
    format_timestamp,
    get_all_corrections,
    get_frustration_events,
    get_projects_summary,
    get_session_summaries,
    get_token_summary,
    get_tool_usage_summary,
    get_user_topics,
)

REPORTS_DIR.mkdir(parents=True, exist_ok=True)


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def snapshot_technical_identity(conn: sqlite3.Connection) -> dict:
    """Snapshot 1: My Technical Identity

    - Personality assessment from writing style
    - Knowledge topology
    - Tool/framework preferences
    - Collaboration style with AI
    """
    topics = get_user_topics(conn, min_length=80)
    sessions = get_session_summaries(conn)
    tools = get_tool_usage_summary(conn)
    projects = get_projects_summary(conn)
    corrections = get_all_corrections(conn)
    tokens = get_token_summary(conn)

    # Sample diverse user messages for personality analysis (cap at 200)
    topic_sample = topics[:200]

    # Tool preferences
    tool_counts: dict[str, int] = {}
    for t in tools:
        tool_counts[t["tool_name"]] = tool_counts.get(t["tool_name"], 0) + t["count"]
    top_tools = sorted(tool_counts.items(), key=lambda x: -x[1])[:20]

    # Project diversity
    project_list = [
        f"- {p['project']} ({p['session_count']} sessions, {p['total_messages']} messages, machines: {p['machines']})"
        for p in projects[:20]
    ]

    # Session stats
    total_sessions = len(sessions)
    total_messages = sum(s["message_count"] for s in sessions)
    machines = list(set(s["machine"] for s in sessions))

    prompt = f"""You are analyzing a developer's complete conversation history with AI coding assistants to build a technical identity profile. This is a holistic snapshot, not a trend analysis.

## Raw Data

### Overview
- Total sessions: {total_sessions}
- Total messages: {total_messages}
- Machines used: {', '.join(machines)}
- Total corrections/pushback from user: {len(corrections)}
- Token usage: {tokens['total_input']:,} input, {tokens['total_output']:,} output, {tokens['total_cache_read']:,} cache read

### Projects worked on
{chr(10).join(project_list)}

### Top tools used
{chr(10).join(f'- {name}: {count}' for name, count in top_tools)}

### Sample of user messages (for writing style and personality analysis)
{chr(10).join(f'---{chr(10)}{t["content"][:500]}' for t in topic_sample[:100])}

### Sample corrections (what the user pushes back on)
{chr(10).join(f'---{chr(10)}User said: {c["content"][:300]}{chr(10)}In response to: {(c["prev_content"] or "")[:200]}' for c in corrections[:50])}

## Your Task

Produce a **Technical Identity Profile** with these sections:

1. **Engineering Temperament**: Is this person a builder, researcher, architect, or operator? Do they optimize for speed or correctness? Control or convenience? How do they handle uncertainty?

2. **Knowledge Topology**: What domains are they strong in? Where are the gaps? What adjacent skills would unlock the most value? Visualize this as tiers: expert / proficient / familiar / gap.

3. **Tool & Framework Preferences**: What patterns emerge? What do they reach for first? What do they avoid?

4. **AI Collaboration Style**: How do they interact with AI assistants? Are they directive or exploratory? Do they brainstorm or command? How much context do they provide? How patient are they?

5. **Personality Traits** (from writing style): Communication style, decision-making approach, risk tolerance, attention to detail, conceptual vs pragmatic thinking.

6. **One Surprising Insight**: Something that emerges from the data that the person probably doesn't realize about themselves.

Be specific and cite evidence from the data. Don't be generic. Don't be flattering -- be accurate.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-technical-identity.md"),
        "data_summary": {
            "sessions": total_sessions,
            "messages": total_messages,
            "corrections": len(corrections),
            "topics_sampled": len(topic_sample),
            "projects": len(projects),
        },
    }


def snapshot_pain_points(conn: sqlite3.Connection) -> dict:
    """Snapshot 2: My Pain Points

    - Frustration tracker
    - Recurring struggles
    - Assumption audit
    - Decision audit
    """
    frustrations = get_frustration_events(conn)
    corrections = get_all_corrections(conn)
    sessions = get_session_summaries(conn)

    # Find sessions with high correction density
    corrections_by_session: dict[str, int] = {}
    for c in corrections:
        sid = c["session_id"]
        corrections_by_session[sid] = corrections_by_session.get(sid, 0) + 1

    problematic_sessions = sorted(
        corrections_by_session.items(), key=lambda x: -x[1]
    )[:20]

    session_lookup = {s["id"]: s for s in sessions}
    problematic_details = []
    for sid, count in problematic_sessions:
        s = session_lookup.get(sid, {})
        problematic_details.append(
            f"- {s.get('project', '?')} ({s.get('machine', '?')}) "
            f"slug={s.get('slug', '?')} "
            f"corrections={count}/{s.get('message_count', '?')} messages"
        )

    prompt = f"""You are analyzing a developer's complete conversation history to identify their pain points with AI coding assistants. This is a holistic snapshot.

## Raw Data

### Frustration Events ({len(frustrations)} total)
{chr(10).join(f'---{chr(10)}"{f["content"][:300]}"{chr(10)}project: {f["project"]} | machine: {f["machine"]} | session msgs: {f["session_messages"]}' for f in frustrations[:80])}

### Corrections / Pushback ({len(corrections)} total)
{chr(10).join(f'---{chr(10)}User: {c["content"][:300]}{chr(10)}Context: {(c["prev_content"] or "")[:200]}{chr(10)}Project: {c["project"]}' for c in corrections[:80])}

### Most Problematic Sessions (by correction density)
{chr(10).join(problematic_details)}

## Your Task

Produce a **Pain Points Report** with these sections:

1. **Frustration Categories**: Group the frustration events by root cause. Examples: "AI misunderstood intent", "AI was too verbose", "AI ignored instructions", "AI made wrong technical choice", "AI hallucinated", "AI was too cautious". Rank by frequency.

2. **Recurring Struggles**: What specific technical tasks or topics consistently produce friction? "Every time they do X, they have to correct the AI about Y."

3. **Assumption Failures**: Cases where the user stated something as fact that turned out wrong, or the AI corrected the user. What does the user take for granted that they shouldn't?

4. **Worst Sessions**: Analyze the most problematic sessions. What went wrong? Was it the user's approach, the AI's limitations, or a mismatch in expectations?

5. **Actionable CLAUDE.md Rules**: Generate 10-15 specific rules that should go into CLAUDE.md files to prevent these frustrations from recurring. Format as bullet points that an AI assistant can follow.

6. **The Pattern Behind the Frustration**: What's the deeper pattern? Is the user fighting the tool? Expecting too much? Not providing enough context? What single behavior change would reduce frustration the most?

Be blunt. Cite specific examples. The goal is self-improvement, not comfort.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-pain-points.md"),
        "data_summary": {
            "frustration_events": len(frustrations),
            "corrections": len(corrections),
            "problematic_sessions": len(problematic_sessions),
        },
    }


def snapshot_opportunity_space(conn: sqlite3.Connection) -> dict:
    """Snapshot 3: My Opportunity Space

    - Knowledge gaps
    - Solution landscape (people/papers/repos to find)
    - Stalled ambitions
    - Cross-pollination opportunities
    """
    topics = get_user_topics(conn, min_length=80)
    projects = get_projects_summary(conn)
    sessions = get_session_summaries(conn)

    # Find short/abandoned sessions (started but < 10 messages)
    abandoned = [s for s in sessions if s["message_count"] < 10]

    # Find mentioned-but-not-built topics (user mentioned wanting something)
    want_messages = [
        t for t in topics
        if any(w in (t["content"] or "").lower() for w in
               ["i want to", "i'd like to", "we should", "it would be nice",
                "i need to", "let's build", "i've been thinking about",
                "someday", "eventually", "we could"])
    ]

    prompt = f"""You are analyzing a developer's complete conversation history to identify their opportunity space -- what they're missing, what exists that they don't know about, and what connections they haven't made.

## Raw Data

### Projects ({len(projects)} total)
{chr(10).join(f'- {p["project"]} ({p["session_count"]} sessions, {p["total_messages"]} msgs)' for p in projects[:25])}

### Substantive user messages (sample of {len(topics)} total, for topic extraction)
{chr(10).join(f'---{chr(10)}{t["content"][:400]}{chr(10)}project: {t["project"]}' for t in topics[:120])}

### Messages expressing wants/ambitions ({len(want_messages)} found)
{chr(10).join(f'---{chr(10)}{w["content"][:400]}{chr(10)}project: {w["project"]}' for w in want_messages[:40])}

### Abandoned/short sessions ({len(abandoned)} sessions with <10 messages)
{chr(10).join(f'- {s["project"]} ({s["machine"]}) {s["message_count"]} msgs' for s in abandoned[:30])}

## Your Task

Produce an **Opportunity Space Report** with these sections:

1. **Knowledge Gaps**: Based on the problems they solve and the questions they ask, what fundamental concepts, tools, or frameworks are they missing that would make their work significantly easier? Think about what a senior mentor would point them toward.

2. **Educational Recommendations**: For each gap, suggest specific resources at multiple levels:
   - **Online courses**: specific Coursera, edX, Udacity, or other MOOC courses with the actual course name and URL where possible
   - **Books/chapters**: specific book + chapter that addresses the gap
   - **Tutorials/talks**: conference talks, blog posts, or hands-on tutorials
   - Be specific -- not "learn more about databases" but "take 'CMU 15-445: Database Systems' on YouTube or Coursera's 'Cloud Computing Specialization' to understand distributed data patterns that would have simplified 3 of your projects."

3. **Solution Landscape**: For the main problems they've worked on, find existing solutions they may not know about. Format as:
   - Problem: [what they were trying to solve]
   - Their approach: [what they built]
   - Existing solutions: [repos, papers, products with URLs where possible]

4. **Stalled Ambitions**: Things they mentioned wanting to build or learn but never followed through on. Why might they have stalled? What would unblock them?

5. **Cross-Pollination**: Unexpected connections between their different projects and domains. Patterns from one area that could solve problems in another.

6. **The One Big Opportunity**: If you could give them one piece of advice about where to invest their learning time for maximum leverage, what would it be?

Be specific. Reference their actual projects and problems. Search your knowledge for real tools, papers, and repos that are relevant.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-opportunity-space.md"),
        "data_summary": {
            "topics_analyzed": len(topics),
            "projects": len(projects),
            "want_messages": len(want_messages),
            "abandoned_sessions": len(abandoned),
        },
    }


def snapshot_productivity_profile(conn: sqlite3.Connection) -> dict:
    """Snapshot 4: My Productivity Profile

    - CLAUDE.md recommendations
    - Delegation patterns
    - Cost analysis
    - High-leverage vs boilerplate ratio
    """
    sessions = get_session_summaries(conn)
    tools = get_tool_usage_summary(conn)
    corrections = get_all_corrections(conn)
    tokens = get_token_summary(conn)
    projects = get_projects_summary(conn)

    # Tool aggregation
    tool_counts: dict[str, int] = {}
    for t in tools:
        tool_counts[t["tool_name"]] = tool_counts.get(t["tool_name"], 0) + t["count"]
    top_tools = sorted(tool_counts.items(), key=lambda x: -x[1])[:20]

    # Session size distribution
    small = sum(1 for s in sessions if s["message_count"] < 10)
    medium = sum(1 for s in sessions if 10 <= s["message_count"] < 50)
    large = sum(1 for s in sessions if 50 <= s["message_count"] < 200)
    huge = sum(1 for s in sessions if s["message_count"] >= 200)

    prompt = f"""You are analyzing a developer's complete AI coding assistant usage to build a productivity profile. Focus on efficiency and actionable improvements.

## Raw Data

### Overview
- Sessions: {len(sessions)} (small<10: {small}, medium: {medium}, large: {large}, huge>200: {huge})
- Total messages: {sum(s['message_count'] for s in sessions)}
- Total tool calls: {sum(s['tool_call_count'] for s in sessions)}
- Corrections: {len(corrections)}
- Tokens: input={tokens['total_input']:,}, output={tokens['total_output']:,}, cache_read={tokens['total_cache_read']:,}

### Top tools
{chr(10).join(f'- {name}: {count}' for name, count in top_tools)}

### Projects by volume
{chr(10).join(f'- {p["project"]}: {p["session_count"]} sessions, {p["total_messages"]} msgs, {p["total_tools"]} tools' for p in projects[:15])}

### Sample corrections for CLAUDE.md extraction
{chr(10).join(f'---{chr(10)}User: {c["content"][:300]}{chr(10)}Project: {c["project"]}' for c in corrections[:60])}

## Your Task

Produce a **Productivity Profile** with these sections:

1. **CLAUDE.md Recommendations**: Extract specific, actionable rules from the corrections data. Group by: global rules (all projects) vs project-specific rules. Format ready to paste into CLAUDE.md files.

2. **Delegation Opportunities**: What repetitive tasks appear across sessions that should be automated, templated, or turned into scripts/hooks? "You've written systemd units N times. You configure rsync M times."

3. **Cost Analysis**: Based on token usage patterns, where is context being wasted? Which sessions have disproportionate cache misses? What CLAUDE.md additions would reduce token waste?

4. **Session Efficiency**: What characterizes the most efficient sessions (high tool calls, few corrections, clear outcomes) vs the least efficient? What predicts a productive session?

5. **Boilerplate vs Creative Ratio**: Estimate what percentage of AI time is spent on scaffolding/config/boilerplate vs genuine problem-solving, architecture, and creative work. What would shift this ratio?

6. **The One Automation**: If you could automate one thing this person does repeatedly, what would have the highest ROI?

Be specific with numbers and examples.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-productivity-profile.md"),
        "data_summary": {
            "sessions": len(sessions),
            "corrections": len(corrections),
            "tools_distinct": len(tool_counts),
        },
    }


def snapshot_daily_digest(conn: sqlite3.Connection) -> dict:
    """Snapshot 5: Daily Digest

    - Unfinished threads
    - Connections to past work
    - Relevant people/papers/repos
    - Yesterday's corrections → rules
    """
    # Get recent sessions (last 48 hours)
    import time
    cutoff = int(time.time()) - 48 * 3600

    recent_sessions = conn.execute("""
        SELECT s.id, s.machine, s.project, s.slug, s.message_count,
               s.tool_call_count, s.ended_at, s.entrypoint
        FROM sessions s
        WHERE s.ended_at > ?
        ORDER BY s.ended_at DESC
    """, (cutoff,)).fetchall()

    recent_messages = conn.execute("""
        SELECT m.content, m.role, m.session_id, m.timestamp, m.project
        FROM messages m
        WHERE m.timestamp > ? AND m.content IS NOT NULL AND length(m.content) > 30
        ORDER BY m.timestamp DESC
        LIMIT 200
    """, (cutoff,)).fetchall()

    recent_corrections = conn.execute("""
        SELECT m.content, m.project, m.session_id
        FROM messages m
        WHERE m.role = 'user' AND m.timestamp > ?
          AND m.content IS NOT NULL AND length(m.content) < 300
          AND (m.content LIKE '%no,%' OR m.content LIKE '%wrong%'
               OR m.content LIKE '%don''t%' OR m.content LIKE '%stop%'
               OR m.content LIKE '%actually%' OR m.content LIKE '%instead%')
        ORDER BY m.timestamp DESC
    """, (cutoff,)).fetchall()

    # Get all-time topics for connection finding
    all_topics = get_user_topics(conn, min_length=100)

    prompt = f"""You are generating a daily digest for a developer based on their last 48 hours of AI coding assistant conversations plus their full conversation history.

## Recent Activity (last 48 hours)

### Sessions ({len(recent_sessions)})
{chr(10).join(f'- {r[2]} ({r[1]}) slug={r[3]} msgs={r[4]} tools={r[5]}' for r in recent_sessions)}

### Recent messages (sample)
{chr(10).join(f'[{r[1]}] {r[0][:300]}{chr(10)}  project: {r[4]}' for r in recent_messages[:60])}

### Recent corrections
{chr(10).join(f'- "{r[0][:200]}" (project: {r[1]})' for r in recent_corrections)}

## Historical context (all-time topic sample, {len(all_topics)} total messages)
{chr(10).join(f'---{chr(10)}{t["content"][:300]}{chr(10)}project: {t["project"]} | date: {format_timestamp(t["timestamp"])}' for t in all_topics[:50])}

## Your Task

Produce a **Daily Digest** with these sections:

1. **Yesterday's Work**: Brief summary of what was accomplished in each session.

2. **Unfinished Threads**: Sessions that ended mid-task, TODOs mentioned but not completed, things that were deferred with "we'll do this later."

3. **Connections**: Links between yesterday's work and past conversations. "Yesterday you worked on X, which connects to when you did Y three weeks ago." Find non-obvious connections.

4. **Corrections → Rules**: Any corrections from the last 48 hours that should become permanent rules. Format as CLAUDE.md entries.

5. **People, Papers, Repos**: Based on what was worked on yesterday, suggest 3-5 relevant external resources (real GitHub repos, real papers, real people to follow) that are directly relevant.

6. **Today's Suggestion**: One specific thing to work on or learn today, based on momentum and gaps.

Keep it concise -- this should be scannable in 2 minutes.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-daily-digest.md"),
        "data_summary": {
            "recent_sessions": len(recent_sessions),
            "recent_messages": len(recent_messages),
            "recent_corrections": len(recent_corrections),
        },
    }


# Registry of all snapshots
SNAPSHOTS = {
    "technical-identity": snapshot_technical_identity,
    "pain-points": snapshot_pain_points,
    "opportunity-space": snapshot_opportunity_space,
    "productivity-profile": snapshot_productivity_profile,
    "daily-digest": snapshot_daily_digest,
}
