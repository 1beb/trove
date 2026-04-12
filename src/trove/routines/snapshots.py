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


def snapshot_cross_disciplinary(conn: sqlite3.Connection) -> dict:
    """Snapshot 6: Cross-Disciplinary Horizons

    Suggests concepts, techniques, and frameworks from completely different
    fields that could transform the user's approach to their work.
    """
    topics = get_user_topics(conn, min_length=80)
    projects = get_projects_summary(conn)
    sessions = get_session_summaries(conn)
    tools = get_tool_usage_summary(conn)

    tool_counts: dict[str, int] = {}
    for t in tools:
        tool_counts[t["tool_name"]] = tool_counts.get(t["tool_name"], 0) + t["count"]
    top_tools = sorted(tool_counts.items(), key=lambda x: -x[1])[:15]

    project_list = [
        f"- {p['project']} ({p['session_count']} sessions, {p['total_messages']} messages)"
        for p in projects[:20]
    ]

    prompt = f"""You are analyzing a developer's complete AI conversation history to recommend cross-disciplinary ideas from OUTSIDE their areas of expertise.

## The User's World (based on {len(sessions)} sessions across {len(projects)} projects)

### Projects
{chr(10).join(project_list)}

### Tools and technologies they use
{chr(10).join(f'- {name}: {count} uses' for name, count in top_tools)}

### Sample of what they work on (substantive messages)
{chr(10).join(f'---{chr(10)}{t["content"][:400]}{chr(10)}project: {t["project"]}' for t in topics[:100])}

## Your Task

This person lives in a specific technical bubble. Your job is to pop it -- but productively. Find ideas from completely different disciplines that would genuinely transform how they think about their problems.

Produce a **Cross-Disciplinary Horizons** report with these sections:

1. **Their Bubble**: In 2-3 sentences, describe the intellectual world they currently inhabit. What assumptions, frameworks, and approaches define their thinking?

2. **From Adjacent Fields** (3-5 suggestions): Ideas from fields that overlap with theirs but that they clearly haven't explored. For each:
   - The field and specific concept
   - Why it's relevant to their actual work (cite a specific project/problem)
   - One concrete resource (book, course, paper, tool) -- prefer Coursera, edX, MIT OCW for courses
   - What would change in their workflow if they adopted this

3. **From Distant Fields** (3-5 suggestions): Ideas from fields that seem unrelated but contain powerful analogies or techniques. Think: ecology for distributed systems, game theory for fraud detection, linguistics for data modeling, behavioral economics for UX. For each:
   - The field and specific concept
   - The surprising connection to their work
   - One accessible entry point (a talk, a popular book, a tool)
   - A specific experiment they could try

4. **From the Humanities** (2-3 suggestions): Philosophy, history, art, literature, or social science concepts that would deepen their thinking. Not "learn to code better" but "think differently about what you're building."

5. **The Uncomfortable Suggestion**: One thing from a field they would probably dismiss or find irrelevant, but that would genuinely change their perspective if they engaged with it seriously. Explain why they'd resist it and why they should do it anyway.

6. **A 30-Day Experiment**: Design a specific, low-commitment experiment that introduces one cross-disciplinary concept into their daily workflow. It should take <15 minutes/day and produce a measurable outcome.

Be bold. Don't suggest things adjacent to their comfort zone. But every suggestion must connect back to their actual work -- no generic "broaden your horizons" advice.

For courses, prefer Coursera, edX, MIT OCW, or Stanford Online. For books, prefer accessible popular science over textbooks. For talks, prefer TED or conference keynotes under 30 minutes.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-cross-disciplinary.md"),
        "data_summary": {
            "topics_analyzed": len(topics),
            "projects": len(projects),
            "sessions": len(sessions),
        },
    }


def snapshot_decision_audit(conn: sqlite3.Connection) -> dict:
    """Snapshot 7: Decision Audit -- where did things go wrong?"""
    corrections = get_all_corrections(conn)
    sessions = get_session_summaries(conn)

    # Find sessions with reverts, circles, re-dos
    high_correction = []
    for s in sessions:
        corr = [c for c in corrections if c["session_id"] == s["id"]]
        if len(corr) >= 3:
            high_correction.append({
                **s,
                "corrections": corr[:10],
                "correction_count": len(corr),
            })
    high_correction.sort(key=lambda x: -x["correction_count"])

    prompt = f"""You are auditing a developer's decision-making across {len(sessions)} AI coding sessions. Your job is to find the BAD decisions -- not the corrections (those are symptoms), but the root cause decisions that led to wasted work.

## Sessions with highest correction density ({len(high_correction)} found)

{chr(10).join(f'''### {s["project"]} ({s["machine"]}) -- {s["correction_count"]} corrections in {s["message_count"]} messages
Slug: {s.get("slug", "none")}
{chr(10).join(f'  - "{c["content"][:250]}"' for c in s["corrections"])}
''' for s in high_correction[:15])}

## All corrections ({len(corrections)} total, sample)
{chr(10).join(f'- [{c["project"]}] "{c["content"][:200]}"' for c in corrections[:80])}

## Your Task

Produce a **Decision Audit** with:

1. **The 5 Worst Decisions**: Not individual errors, but strategic/architectural decisions that caused cascading problems. "Choosing to use X instead of Y cost N corrections across M sessions." Be specific about what the right decision would have been.

2. **Decision Anti-Patterns**: Recurring decision-making failures. "This person consistently underestimates X", "They always pick the complex solution when the simple one works", "They skip brainstorming and pay for it later."

3. **The Hidden Cost**: Estimate how many messages/sessions were wasted by each bad decision pattern. Be quantitative.

4. **Decision Rules**: 5-7 concrete rules this person should follow before making technical decisions. Format as a checklist they can actually use.

5. **What Would a Mentor Say?**: If a senior engineer reviewed these sessions, what one piece of advice would they give?

Be harsh but constructive. The goal is to prevent future bad decisions, not to assign blame.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-decision-audit.md"),
        "data_summary": {
            "sessions_analyzed": len(sessions),
            "high_correction_sessions": len(high_correction),
            "total_corrections": len(corrections),
        },
    }


def snapshot_unfinished_business(conn: sqlite3.Connection) -> dict:
    """Snapshot 8: Unfinished Business -- what's been left incomplete?"""
    sessions = get_session_summaries(conn)
    topics = get_user_topics(conn, min_length=50)

    # Find deferred/abandoned signals
    deferred = conn.execute("""
        SELECT m.content, m.session_id, s.project, m.timestamp, s.slug, s.message_count
        FROM messages m
        JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL
          AND (m.content LIKE '%later%' OR m.content LIKE '%todo%'
               OR m.content LIKE '%we should%' OR m.content LIKE '%eventually%'
               OR m.content LIKE '%circle back%' OR m.content LIKE '%next time%'
               OR m.content LIKE '%for now%' OR m.content LIKE '%park this%'
               OR m.content LIKE '%come back to%' OR m.content LIKE '%skip%for now%'
               OR m.content LIKE '%not right now%' OR m.content LIKE '%another time%')
          AND length(m.content) BETWEEN 20 AND 500
          AND m.type != 'history'
        ORDER BY m.timestamp DESC
    """).fetchall()

    # Short sessions (likely abandoned)
    abandoned = [s for s in sessions if s["message_count"] and s["message_count"] < 8
                 and s["message_count"] > 1]

    prompt = f"""You are reviewing a developer's complete conversation history to find everything that's been left unfinished, deferred, or abandoned.

## Deferred Tasks ({len(deferred)} signals found)
{chr(10).join(f'- [{r["project"]}] slug={r["slug"]} ({r["message_count"]} msgs): "{r["content"][:300]}"' for r in deferred[:60])}

## Abandoned Sessions ({len(abandoned)} sessions with 2-7 messages)
{chr(10).join(f'- {s["project"]} ({s["machine"]}) slug={s.get("slug","?")} msgs={s["message_count"]}' for s in abandoned[:40])}

## All Sessions for context ({len(sessions)} total)
{chr(10).join(f'- {s["project"]} msgs={s["message_count"]} tools={s["tool_call_count"]}' for s in sessions[:50])}

## Your Task

Produce an **Unfinished Business** report:

1. **Active Threads**: Things explicitly deferred that should be picked back up. For each: what was it, why was it deferred, and what's the next concrete step to resume it.

2. **Abandoned Projects**: Sessions/projects that were started with apparent intent but never completed. Speculate on why they stalled and whether they're worth reviving.

3. **Implicit TODOs**: Things that were discussed but not flagged as "later" -- problems identified but never solved, ideas mentioned but never acted on.

4. **The Priority Stack**: If the user had one week to clear their backlog, which 5 items should they tackle and in what order? Consider dependencies and momentum.

5. **What to Let Go**: Things that are no longer worth pursuing. Give permission to abandon them and explain why.

Be practical. This is a triage exercise, not a guilt trip.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-unfinished-business.md"),
        "data_summary": {
            "deferred_signals": len(deferred),
            "abandoned_sessions": len(abandoned),
        },
    }


def snapshot_knowledge_graph(conn: sqlite3.Connection) -> dict:
    """Snapshot 9: Knowledge Graph -- what do I know, and how is it connected?"""
    topics = get_user_topics(conn, min_length=80)
    projects = get_projects_summary(conn)
    tools = get_tool_usage_summary(conn)
    sessions = get_session_summaries(conn)

    tool_counts: dict[str, int] = {}
    for t in tools:
        tool_counts[t["tool_name"]] = tool_counts.get(t["tool_name"], 0) + t["count"]

    prompt = f"""You are building a knowledge graph from a developer's complete AI conversation history. Your job is to extract entities and relationships from their actual work, not from general knowledge.

## Projects ({len(projects)} total)
{chr(10).join(f'- {p["project"]} ({p["session_count"]} sessions, {p["total_messages"]} msgs, machines: {p["machines"]})' for p in projects[:25])}

## Tools used ({len(tool_counts)} distinct)
{chr(10).join(f'- {name}: {count}' for name, count in sorted(tool_counts.items(), key=lambda x: -x[1])[:25])}

## Substantive conversations (sample of {len(topics)})
{chr(10).join(f'---{chr(10)}{t["content"][:400]}{chr(10)}project: {t["project"]}' for t in topics[:100])}

## Your Task

Produce a **Knowledge Graph** report:

1. **Entity Extraction**: List all significant entities mentioned across conversations. Categorize as:
   - **Technologies**: languages, frameworks, databases, tools, services
   - **Concepts**: algorithms, patterns, methodologies, theories
   - **Infrastructure**: machines, services, networks, deployments
   - **Data**: datasets, APIs, data sources, file formats
   - **People/Orgs**: collaborators, vendors, communities mentioned

2. **Relationship Map**: For the top 20 entities, describe how they connect. "SQLite is used in trove for search, in ygdpd for caching, never with DuckDB despite both being mentioned."

3. **Cluster Analysis**: Group entities into 5-7 knowledge domains. For each domain: depth (expert/proficient/familiar), breadth (narrow/moderate/wide), and recency (active/dormant).

4. **Missing Connections**: Entities that SHOULD be connected based on the user's work but aren't. "You use Prometheus for metrics and SQLite for data, but never considered SQLite as a Prometheus storage backend."

5. **The Knowledge Map**: Describe the overall shape. Is it a deep narrow spike? A broad shallow plateau? Multiple disconnected islands? What does the shape tell us about this person's career trajectory?

Think like a graph database -- entities are nodes, usage patterns are edges.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-knowledge-graph.md"),
        "data_summary": {
            "topics": len(topics),
            "projects": len(projects),
            "tools": len(tool_counts),
        },
    }


def snapshot_serendipity(conn: sqlite3.Connection) -> dict:
    """Snapshot 10: Serendipity Engine -- unexpected connections between unrelated work."""
    topics = get_user_topics(conn, min_length=100)
    projects = get_projects_summary(conn)
    sessions = get_session_summaries(conn)

    # Get messages from different projects for cross-pollination
    project_messages: dict[str, list] = {}
    for t in topics:
        p = t.get("project", "")
        if p not in project_messages:
            project_messages[p] = []
        if len(project_messages[p]) < 15:
            project_messages[p].append(t["content"][:400])

    project_sections = []
    for p, msgs in sorted(project_messages.items(), key=lambda x: -len(x[1]))[:10]:
        project_sections.append(f"### {p}\n" + chr(10).join(f'- {m}' for m in msgs[:8]))

    prompt = f"""You are a serendipity engine. Your job is to find UNEXPECTED connections between this developer's different projects and topics. Not obvious connections -- surprising ones that reveal deeper patterns or transferable solutions.

## Projects and their conversations

{chr(10).join(project_sections)}

## Your Task

Produce a **Serendipity Report** with:

1. **5 Surprising Connections**: For each, explain:
   - The two (or more) projects/topics being connected
   - Why the connection is non-obvious
   - What concrete insight or technique transfers between them
   - A specific action the user could take to exploit this connection

2. **The Meta-Pattern**: Step back and look at ALL the projects together. What is the underlying theme or drive that connects everything this person works on? This should be something they haven't articulated themselves.

3. **The Outsider's Perspective**: If someone from a completely different field looked at this body of work, what would they see that an insider wouldn't? What would a biologist notice? An architect? A musician?

4. **The Collision Experiment**: Propose 3 specific experiments where the user deliberately combines elements from two unrelated projects to see what happens. These should be small, low-risk, high-potential experiments.

5. **The Question They Haven't Asked**: Based on everything in their conversation history, what is the most important question they should be asking but aren't?

Be creative. Be bold. The whole point of serendipity is that it can't be predicted -- but it can be provoked.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-serendipity.md"),
        "data_summary": {
            "projects_analyzed": len(project_messages),
            "topics": len(topics),
        },
    }


def snapshot_mentorship(conn: sqlite3.Connection) -> dict:
    """Snapshot 11: Mentorship Extraction -- what would I tell junior me?"""
    corrections = get_all_corrections(conn)
    topics = get_user_topics(conn, min_length=80)
    sessions = get_session_summaries(conn)
    tools = get_tool_usage_summary(conn)

    prompt = f"""You are extracting engineering wisdom from a developer's complete conversation history. Your job is to synthesize their corrections, preferences, and hard-won knowledge into advice they would give to a junior version of themselves.

## Corrections and lessons learned ({len(corrections)} total)
{chr(10).join(f'- [{c["project"]}] "{c["content"][:250]}"' for c in corrections[:80])}

## How they work (sample of {len(topics)} substantive messages)
{chr(10).join(f'---{chr(10)}{t["content"][:300]}{chr(10)}project: {t["project"]}' for t in topics[:60])}

## Session patterns ({len(sessions)} sessions)
- Avg messages per session: {sum(s['message_count'] or 0 for s in sessions) / max(len(sessions), 1):.0f}
- Projects: {len(set(s['project'] for s in sessions if s['project']))}

## Your Task

Produce a **Mentorship Document** -- a letter from this developer's experienced self to their junior self:

1. **The 10 Commandments**: The most important engineering principles this person has learned through practice (not theory). Each should be derived from specific corrections or patterns in the data. Format: the rule, then the story behind it.

2. **Toolkit Wisdom**: For each major tool/technology they use, the non-obvious thing they learned. "SQLite: always use WAL mode. Rsync: --append only works on append-only files. vLLM: always specify chat_openai, never chat_bedrock_anthropic."

3. **Process Advice**: How should they structure their work sessions? What length works? When should they brainstorm vs build? When should they take a break? Based on actual session data.

4. **The Mistakes Worth Making Again**: Some mistakes are learning opportunities. Which of their errors taught them something valuable? Which would they deliberately make again in a new domain?

5. **The Letter**: Write a 300-word letter from their future self. Personal, specific, honest. Reference actual projects and decisions. This should feel like something only THEY could write, not generic advice.

Write with warmth and specificity. This is a personal document, not a blog post.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-mentorship.md"),
        "data_summary": {
            "corrections": len(corrections),
            "topics": len(topics),
            "sessions": len(sessions),
        },
    }


def snapshot_energy_map(conn: sqlite3.Connection) -> dict:
    """Snapshot 12: Energy & Motivation Map -- what energizes vs drains?"""
    sessions = get_session_summaries(conn)
    corrections = get_all_corrections(conn)
    frustrations = get_frustration_events(conn)

    # Classify sessions by engagement signals
    corr_by_session = {}
    for c in corrections:
        corr_by_session.setdefault(c["session_id"], []).append(c)
    frust_by_session = {}
    for f in frustrations:
        frust_by_session.setdefault(f["session_id"], []).append(f)

    session_details = []
    for s in sessions:
        if not s["message_count"]:
            continue
        n_corr = len(corr_by_session.get(s["id"], []))
        n_frust = len(frust_by_session.get(s["id"], []))
        density = (s["tool_call_count"] or 0) / max(s["message_count"], 1)
        duration_min = ((s["ended_at"] or 0) - (s["started_at"] or 0)) / 60 if s["started_at"] and s["ended_at"] else 0
        session_details.append({
            "project": s["project"],
            "machine": s["machine"],
            "messages": s["message_count"],
            "tools": s["tool_call_count"],
            "corrections": n_corr,
            "frustrations": n_frust,
            "tool_density": round(density, 2),
            "duration_min": round(duration_min, 1),
            "slug": s.get("slug", ""),
        })

    session_details.sort(key=lambda x: -x["messages"])

    prompt = f"""You are mapping a developer's energy and motivation patterns from their AI conversation history. Long, engaged, low-frustration sessions indicate energy. Short, terse, high-correction sessions indicate drainage.

## Session Data ({len(session_details)} sessions with engagement metrics)

### Longest/most engaged sessions (high energy candidates)
{chr(10).join(f'- {s["project"]} | {s["messages"]} msgs | {s["tools"]} tools | density={s["tool_density"]} | corrections={s["corrections"]} | frustrations={s["frustrations"]} | {s["duration_min"]}min | slug={s["slug"]}' for s in session_details[:30])}

### Short/abandoned sessions (low energy candidates)
{chr(10).join(f'- {s["project"]} | {s["messages"]} msgs | corrections={s["corrections"]} | {s["duration_min"]}min' for s in session_details[-30:] if s["messages"] > 1)}

## Your Task

Produce an **Energy & Motivation Map**:

1. **Energy Sources**: Topics, projects, and types of work that produce sustained engagement (long sessions, high tool density, low corrections). What lights this person up?

2. **Energy Drains**: Topics and tasks that produce short, frustrated, or abandoned sessions. What do they endure but not enjoy?

3. **Flow Indicators**: Sessions where tool density is high and corrections are low suggest flow state. When and where does flow happen? What conditions enable it?

4. **The Energy Budget**: If this person has 8 hours of focused work per day, how should they allocate it across energy sources vs drains? What ratio of energizing to draining work is sustainable?

5. **Career Signal**: What does this energy map say about where their career should go? What roles, projects, or domains would maximize their natural energy?

6. **The One Change**: What single change to their daily work routine would maximize energy and minimize drain?

Be honest about what drains them, even if it's important work.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-energy-map.md"),
        "data_summary": {
            "sessions": len(session_details),
            "high_energy": sum(1 for s in session_details if s["messages"] >= 50 and s["corrections"] <= 2),
            "low_energy": sum(1 for s in session_details if s["messages"] < 10),
        },
    }


def snapshot_collaboration_fingerprint(conn: sqlite3.Connection) -> dict:
    """Snapshot 13: How do I work with AI?"""
    sessions = get_session_summaries(conn)
    corrections = get_all_corrections(conn)
    topics = get_user_topics(conn, min_length=20)

    # Compute interaction metrics
    questions = conn.execute("""
        SELECT COUNT(*) AS cnt FROM messages
        WHERE role = 'user' AND content LIKE '%?%' AND type != 'history'
          AND content IS NOT NULL AND length(content) > 10
    """).fetchone()["cnt"]

    commands = conn.execute("""
        SELECT COUNT(*) AS cnt FROM messages
        WHERE role = 'user' AND content NOT LIKE '%?%' AND type != 'history'
          AND content IS NOT NULL AND length(content) BETWEEN 5 AND 200
    """).fetchone()["cnt"]

    short_msgs = conn.execute("""
        SELECT COUNT(*) AS cnt FROM messages
        WHERE role = 'user' AND content IS NOT NULL AND length(content) < 50 AND type != 'history'
    """).fetchone()["cnt"]

    long_msgs = conn.execute("""
        SELECT COUNT(*) AS cnt FROM messages
        WHERE role = 'user' AND content IS NOT NULL AND length(content) > 500 AND type != 'history'
    """).fetchone()["cnt"]

    total_user = conn.execute("""
        SELECT COUNT(*) AS cnt FROM messages WHERE role = 'user' AND type != 'history'
    """).fetchone()["cnt"]

    prompt = f"""You are profiling how a developer collaborates with AI coding assistants. This is not about what they build -- it's about HOW they interact.

## Quantitative Profile
- Total sessions: {len(sessions)}
- Total user messages: {total_user}
- Questions (contains ?): {questions} ({questions * 100 // max(total_user, 1)}%)
- Commands (no ?, <200 chars): {commands} ({commands * 100 // max(total_user, 1)}%)
- Short messages (<50 chars): {short_msgs} ({short_msgs * 100 // max(total_user, 1)}%)
- Long messages (>500 chars): {long_msgs} ({long_msgs * 100 // max(total_user, 1)}%)
- Total corrections: {len(corrections)}
- Correction rate: {len(corrections) * 100 / max(total_user, 1):.1f}%

## Sample interactions showing collaboration style
{chr(10).join(f'- "{t["content"][:300]}"' for t in topics[:80])}

## Sample corrections showing pushback style
{chr(10).join(f'- "{c["content"][:200]}"' for c in corrections[:40])}

## Your Task

Produce a **Collaboration Fingerprint**:

1. **Interaction Archetype**: Is this person a Director (tells AI what to do), Explorer (asks AI to investigate), Pair Programmer (iterates together), or Delegator (hands off entire tasks)? Support with evidence. Most people are a mix -- describe the mix.

2. **Communication Efficiency**: How much context do they provide? Do they over-explain or under-explain? How many round-trips does it take to get what they want? Score 1-10 with evidence.

3. **Trust Level**: When do they trust the AI's output and when don't they? What topics get scrutinized vs accepted? How has trust evolved across sessions?

4. **Feedback Style**: How do they correct? Terse ("wrong")? Explanatory ("no, because X")? Frustrated ("ugh just do X")? What does their correction style reveal?

5. **Optimal AI Configuration**: Based on this fingerprint, what's the ideal AI assistant configuration for this person? Verbosity level, autonomy level, confirmation frequency, explanation depth.

6. **Collaboration Score**: Rate their AI collaboration effectiveness 1-100. What specific changes would improve it the most?

Be analytical, not flattering. Use the numbers.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-collaboration-fingerprint.md"),
        "data_summary": {
            "sessions": len(sessions),
            "total_user_messages": total_user,
            "questions": questions,
            "commands": commands,
            "corrections": len(corrections),
        },
    }


def snapshot_solution_landscape(conn: sqlite3.Connection) -> dict:
    """Snapshot 14: Solution Landscape -- who's already solving my problems?"""
    topics = get_user_topics(conn, min_length=100)
    projects = get_projects_summary(conn)
    sessions = get_session_summaries(conn)

    prompt = f"""You are a technology scout. Your job is to find existing solutions -- papers, repos, products, communities -- for the problems this developer is actively working on. They may be reinventing wheels without knowing it.

## Their projects and what they work on ({len(projects)} projects)
{chr(10).join(f'- {p["project"]} ({p["session_count"]} sessions, {p["total_messages"]} msgs)' for p in projects[:20])}

## What they're actually doing (sample of {len(topics)} messages)
{chr(10).join(f'---{chr(10)}{t["content"][:400]}{chr(10)}project: {t["project"]}' for t in topics[:100])}

## Your Task

Produce a **Solution Landscape** report:

For each of their top 5-7 active problem areas:

1. **The Problem**: What are they trying to solve? (Inferred from their conversations, not stated by them.)

2. **Their Current Approach**: How are they solving it now?

3. **Existing Solutions**:
   - **Open Source**: GitHub repos with real URLs, stars, and active maintenance status. Not theoretical -- repos that solve THIS specific problem.
   - **Commercial Products**: SaaS or tools that address this. Include pricing tier if known.
   - **Academic Papers**: ArXiv or conference papers that address the underlying problem. Include titles and years.
   - **Communities**: Subreddits, Discord servers, mailing lists where practitioners discuss this problem.

4. **People to Follow**: Specific researchers, developers, or practitioners working on this problem. Twitter/GitHub handles where possible.

5. **The Reinvention Assessment**: For each problem area, score 1-5 on how much they're reinventing vs leveraging existing work. 1 = completely custom when great solutions exist, 5 = appropriately building on existing tools.

Be specific. Real URLs, real names, real repos. Don't suggest things that don't exist.
"""

    return {
        "prompt": prompt,
        "output_path": str(REPORTS_DIR / f"{_today()}-solution-landscape.md"),
        "data_summary": {
            "projects": len(projects),
            "topics": len(topics),
        },
    }


# Registry of all snapshots
SNAPSHOTS = {
    "technical-identity": snapshot_technical_identity,
    "pain-points": snapshot_pain_points,
    "opportunity-space": snapshot_opportunity_space,
    "productivity-profile": snapshot_productivity_profile,
    "daily-digest": snapshot_daily_digest,
    "cross-disciplinary": snapshot_cross_disciplinary,
    "decision-audit": snapshot_decision_audit,
    "unfinished-business": snapshot_unfinished_business,
    "knowledge-graph": snapshot_knowledge_graph,
    "serendipity": snapshot_serendipity,
    "mentorship": snapshot_mentorship,
    "energy-map": snapshot_energy_map,
    "collaboration-fingerprint": snapshot_collaboration_fingerprint,
    "solution-landscape": snapshot_solution_landscape,
}
