"""Pre-computed cross-cutting insights from conversation data.

These are surprising patterns, correlations, and connections that a human
wouldn't notice by reading their own conversations. No LLM needed for
detection -- only SQL and Python. The results feed into routine prompts
to give the LLM pre-digested insights to expand on.
"""

from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone


def detect_all(conn: sqlite3.Connection) -> list[dict]:
    """Run all connection detectors and return a list of insights.

    Each insight is a dict with:
        - type: detector name
        - title: short human-readable title
        - detail: longer explanation with evidence
        - strength: float 0-1 (how surprising/significant)
    """
    insights = []
    detectors = [
        detect_cross_project_patterns,
        detect_temporal_coincidences,
        detect_correction_clustering,
        detect_tool_adoption_drift,
        detect_frustration_predictors,
        detect_skill_transfer_gaps,
        detect_abandoned_threads,
        detect_session_length_vs_quality,
        detect_repeated_questions,
        detect_time_of_day_patterns,
    ]
    for detector in detectors:
        try:
            results = detector(conn)
            insights.extend(results)
        except Exception:
            continue

    insights.sort(key=lambda x: -x.get("strength", 0))
    return insights


def detect_cross_project_patterns(conn: sqlite3.Connection) -> list[dict]:
    """Find similar corrections or struggles across different projects."""
    insights = []

    # Get corrections grouped by project
    rows = conn.execute("""
        SELECT m.content, m.session_id, s.project, m.timestamp
        FROM messages m
        JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL
          AND length(m.content) BETWEEN 10 AND 500
          AND (m.content LIKE '%wrong%' OR m.content LIKE '%don''t%'
               OR m.content LIKE '%actually%' OR m.content LIKE '%instead%'
               OR m.content LIKE '%that''s not%')
          AND s.project IS NOT NULL AND s.project != ''
        ORDER BY m.timestamp
    """).fetchall()

    # Group by project
    by_project: dict[str, list] = defaultdict(list)
    for r in rows:
        by_project[r["project"]].append({
            "content": r["content"][:200],
            "timestamp": r["timestamp"],
        })

    # Find projects that share correction keywords
    projects = list(by_project.keys())
    for i, p1 in enumerate(projects):
        words1 = set()
        for c in by_project[p1]:
            words1.update(w.lower().strip(".,;:!?") for w in c["content"].split() if len(w) > 4)
        for p2 in projects[i + 1:]:
            words2 = set()
            for c in by_project[p2]:
                words2.update(w.lower().strip(".,;:!?") for w in c["content"].split() if len(w) > 4)
            overlap = words1 & words2 - {"wrong", "don't", "actually", "instead", "should", "about", "think", "would", "could", "these", "those", "their", "there", "where", "which", "please"}
            if len(overlap) >= 3:
                insights.append({
                    "type": "cross_project_pattern",
                    "title": f"Same struggles in {_short_project(p1)} and {_short_project(p2)}",
                    "detail": f"Corrections in both projects share keywords: {', '.join(sorted(list(overlap)[:8]))}. "
                              f"{_short_project(p1)} has {len(by_project[p1])} corrections, "
                              f"{_short_project(p2)} has {len(by_project[p2])}.",
                    "strength": min(len(overlap) / 10, 1.0),
                    "projects": [p1, p2],
                    "shared_keywords": sorted(list(overlap)[:10]),
                })

    return insights[:5]


def detect_temporal_coincidences(conn: sqlite3.Connection) -> list[dict]:
    """Find projects that are always worked on together or in sequence."""
    insights = []

    rows = conn.execute("""
        SELECT id, machine, project, started_at, ended_at
        FROM sessions
        WHERE project IS NOT NULL AND project != '' AND started_at IS NOT NULL
        ORDER BY started_at
    """).fetchall()

    # Find sessions that follow each other within 2 hours
    transitions = Counter()
    for i in range(len(rows) - 1):
        s1, s2 = rows[i], rows[i + 1]
        if s1["machine"] != s2["machine"]:
            continue
        gap = (s2["started_at"] or 0) - (s1["ended_at"] or 0)
        if 0 < gap < 7200:  # within 2 hours
            p1, p2 = _short_project(s1["project"]), _short_project(s2["project"])
            if p1 != p2:
                pair = tuple(sorted([p1, p2]))
                transitions[pair] += 1

    for (p1, p2), count in transitions.most_common(5):
        if count >= 3:
            insights.append({
                "type": "temporal_coincidence",
                "title": f"{p1} and {p2} always worked together ({count} times)",
                "detail": f"You switch between {p1} and {p2} within 2 hours "
                          f"in {count} instances. These projects may share context "
                          f"or one triggers work on the other.",
                "strength": min(count / 8, 1.0),
            })

    # Find projects that are always abandoned
    project_sessions = defaultdict(list)
    for r in rows:
        project_sessions[_short_project(r["project"])].append(r)

    for project, sessions in project_sessions.items():
        short = sum(1 for s in sessions if (s["ended_at"] or 0) - (s["started_at"] or 0) < 600)
        if len(sessions) >= 3 and short / len(sessions) > 0.6:
            insights.append({
                "type": "always_abandoned",
                "title": f"{project}: {short}/{len(sessions)} sessions last <10 minutes",
                "detail": f"You start {project} often but rarely sustain a session. "
                          f"{short} of {len(sessions)} sessions ended within 10 minutes. "
                          f"Either the task is quick or you keep bouncing off it.",
                "strength": 0.7,
            })

    return insights


def detect_correction_clustering(conn: sqlite3.Connection) -> list[dict]:
    """Find when corrections happen within sessions (early, middle, late)."""
    insights = []

    rows = conn.execute("""
        SELECT m.session_id, m.timestamp, s.started_at, s.ended_at, s.message_count,
               s.project, s.machine
        FROM messages m
        JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL
          AND length(m.content) < 500
          AND (m.content LIKE '%wrong%' OR m.content LIKE '%don''t%'
               OR m.content LIKE '%actually%' OR m.content LIKE '%that''s not%')
          AND s.started_at IS NOT NULL AND s.ended_at IS NOT NULL
          AND s.ended_at > s.started_at
    """).fetchall()

    if not rows:
        return insights

    # Calculate position of each correction within its session (0.0 = start, 1.0 = end)
    positions = []
    for r in rows:
        duration = r["ended_at"] - r["started_at"]
        if duration > 0:
            pos = (r["timestamp"] - r["started_at"]) / duration
            positions.append(min(max(pos, 0), 1))

    if len(positions) < 10:
        return insights

    early = sum(1 for p in positions if p < 0.33)
    middle = sum(1 for p in positions if 0.33 <= p < 0.66)
    late = sum(1 for p in positions if p >= 0.66)
    total = len(positions)

    if early / total > 0.5:
        insights.append({
            "type": "correction_clustering",
            "title": f"{early}/{total} corrections happen in the first third of sessions",
            "detail": f"Early: {early} ({early*100//total}%), Middle: {middle} ({middle*100//total}%), "
                      f"Late: {late} ({late*100//total}%). Corrections cluster at session start, "
                      f"suggesting the AI needs more upfront context to avoid early mistakes. "
                      f"Better CLAUDE.md files would reduce this.",
            "strength": 0.8,
        })
    elif late / total > 0.5:
        insights.append({
            "type": "correction_clustering",
            "title": f"{late}/{total} corrections happen in the final third of sessions",
            "detail": f"Early: {early} ({early*100//total}%), Middle: {middle} ({middle*100//total}%), "
                      f"Late: {late} ({late*100//total}%). Corrections cluster late, "
                      f"suggesting fatigue or context drift. Consider breaking long sessions.",
            "strength": 0.8,
        })

    return insights


def detect_tool_adoption_drift(conn: sqlite3.Connection) -> list[dict]:
    """Find tools that were used heavily then abandoned, or vice versa."""
    insights = []

    rows = conn.execute("""
        SELECT tc.tool_name, m.timestamp
        FROM tool_calls tc
        JOIN messages m ON tc.message_uuid = m.id
        WHERE m.timestamp > 0
        ORDER BY m.timestamp
    """).fetchall()

    if not rows:
        return insights

    # Split into first half and second half by time
    timestamps = [r["timestamp"] for r in rows]
    midpoint = (min(timestamps) + max(timestamps)) // 2

    first_half: Counter = Counter()
    second_half: Counter = Counter()
    for r in rows:
        if r["timestamp"] < midpoint:
            first_half[r["tool_name"]] += 1
        else:
            second_half[r["tool_name"]] += 1

    all_tools = set(first_half.keys()) | set(second_half.keys())
    for tool in all_tools:
        f = first_half.get(tool, 0)
        s = second_half.get(tool, 0)
        total = f + s
        if total < 10:
            continue

        if f > 0 and s == 0:
            insights.append({
                "type": "tool_abandoned",
                "title": f"Stopped using {tool} (was {f} calls, now 0)",
                "detail": f"{tool} was used {f} times in earlier sessions but "
                          f"hasn't been used since. Was it replaced, forgotten, or "
                          f"just not needed anymore?",
                "strength": min(f / 50, 0.9),
            })
        elif f == 0 and s > 0:
            insights.append({
                "type": "tool_adopted",
                "title": f"Started using {tool} (0 before, now {s} calls)",
                "detail": f"{tool} wasn't used in earlier sessions but has {s} calls "
                          f"recently. New capability or workflow shift?",
                "strength": min(s / 50, 0.9),
            })
        elif total > 20 and f > 0:
            ratio = s / f
            if ratio < 0.2:
                insights.append({
                    "type": "tool_declining",
                    "title": f"{tool} usage dropped {100 - int(ratio * 100)}% ({f} → {s})",
                    "detail": f"Usage of {tool} fell from {f} to {s} calls. "
                              f"Declining interest or found a better approach?",
                    "strength": 0.6,
                })
            elif ratio > 5:
                insights.append({
                    "type": "tool_surging",
                    "title": f"{tool} usage up {int(ratio * 100)}% ({f} → {s})",
                    "detail": f"Usage of {tool} grew from {f} to {s} calls. "
                              f"New workflow dependency?",
                    "strength": 0.6,
                })

    return insights[:5]


def detect_frustration_predictors(conn: sqlite3.Connection) -> list[dict]:
    """Find words or patterns in user messages that predict frustration later in the session."""
    insights = []

    # Get all sessions with frustration events
    frustrated_sessions = set()
    for r in conn.execute("""
        SELECT DISTINCT m.session_id
        FROM messages m
        WHERE m.role = 'user' AND m.content IS NOT NULL AND length(m.content) < 300
          AND (m.content LIKE '%wrong%' OR m.content LIKE '%ugh%'
               OR m.content LIKE '%just do%' OR m.content LIKE '%come on%')
    """).fetchall():
        frustrated_sessions.add(r["session_id"])

    if not frustrated_sessions:
        return insights

    # Get all sessions
    all_sessions = set()
    for r in conn.execute("SELECT id FROM sessions").fetchall():
        all_sessions.add(r["id"])

    calm_sessions = all_sessions - frustrated_sessions

    if not calm_sessions:
        return insights

    # Count word frequency in early messages of frustrated vs calm sessions
    def get_early_words(session_ids: set) -> Counter:
        words: Counter = Counter()
        placeholders = ",".join("?" * len(session_ids))
        for r in conn.execute(f"""
            SELECT m.content FROM messages m
            WHERE m.session_id IN ({placeholders})
              AND m.role = 'user' AND m.content IS NOT NULL
              AND length(m.content) BETWEEN 10 AND 500
              AND m.type != 'history'
            LIMIT 5000
        """, list(session_ids)).fetchall():
            for w in r["content"].lower().split():
                w = w.strip(".,;:!?\"'()[]{}<>")
                if len(w) > 3:
                    words[w] += 1
        return words

    frustrated_words = get_early_words(frustrated_sessions)
    calm_words = get_early_words(calm_sessions)

    # Find words disproportionately present in frustrated sessions
    n_frust = max(len(frustrated_sessions), 1)
    n_calm = max(len(calm_sessions), 1)

    predictors = []
    for word, fcount in frustrated_words.most_common(200):
        ccount = calm_words.get(word, 0)
        frate = fcount / n_frust
        crate = ccount / n_calm
        if crate > 0 and frate / crate > 2.0 and fcount >= 5:
            predictors.append((word, frate / crate, fcount))

    predictors.sort(key=lambda x: -x[1])
    if predictors[:5]:
        top = predictors[:5]
        insights.append({
            "type": "frustration_predictors",
            "title": f"Words that predict frustration: {', '.join(w for w, _, _ in top)}",
            "detail": "These words appear 2x+ more often in sessions that end with frustration "
                      "than in calm sessions: " +
                      "; ".join(f"'{w}' ({r:.1f}x more likely, {c} occurrences)" for w, r, c in top),
            "strength": 0.85,
        })

    return insights


def detect_skill_transfer_gaps(conn: sqlite3.Connection) -> list[dict]:
    """Find tools/techniques used in one project but not in another where they'd help."""
    insights = []

    # Get tool usage by project
    rows = conn.execute("""
        SELECT s.project, tc.tool_name, COUNT(*) AS cnt
        FROM tool_calls tc
        JOIN messages m ON tc.message_uuid = m.id
        JOIN sessions s ON m.session_id = s.id
        WHERE s.project IS NOT NULL AND s.project != ''
        GROUP BY s.project, tc.tool_name
        HAVING cnt >= 5
    """).fetchall()

    project_tools: dict[str, dict[str, int]] = defaultdict(dict)
    for r in rows:
        project_tools[_short_project(r["project"])][r["tool_name"]] = r["cnt"]

    projects = list(project_tools.keys())
    for i, p1 in enumerate(projects):
        for p2 in projects[i + 1:]:
            tools1 = set(project_tools[p1].keys())
            tools2 = set(project_tools[p2].keys())
            only_in_1 = tools1 - tools2 - {"Bash", "Read", "Write", "Edit", "Glob", "Grep"}
            only_in_2 = tools2 - tools1 - {"Bash", "Read", "Write", "Edit", "Glob", "Grep"}

            for tool in only_in_1:
                if project_tools[p1][tool] >= 10:
                    insights.append({
                        "type": "skill_transfer_gap",
                        "title": f"{tool} used in {p1} ({project_tools[p1][tool]}x) but never in {p2}",
                        "detail": f"You use {tool} heavily in {p1} but not at all in {p2}. "
                                  f"Could {p2} benefit from this tool?",
                        "strength": 0.5,
                    })

    return insights[:5]


def detect_abandoned_threads(conn: sqlite3.Connection) -> list[dict]:
    """Find topics the user mentioned wanting to do but never followed up on."""
    insights = []

    rows = conn.execute("""
        SELECT m.content, m.session_id, s.project, m.timestamp
        FROM messages m
        JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL
          AND (m.content LIKE '%later%' OR m.content LIKE '%todo%'
               OR m.content LIKE '%we should%' OR m.content LIKE '%eventually%'
               OR m.content LIKE '%circle back%' OR m.content LIKE '%next time%'
               OR m.content LIKE '%I want to%' OR m.content LIKE '%let''s do that later%')
          AND length(m.content) BETWEEN 20 AND 500
          AND m.type != 'history'
        ORDER BY m.timestamp DESC
        LIMIT 50
    """).fetchall()

    if rows:
        insights.append({
            "type": "abandoned_threads",
            "title": f"{len(rows)} deferred tasks found ('later', 'todo', 'next time')",
            "detail": "Recent examples:\n" + "\n".join(
                f"  - [{_short_project(r['project'])}] \"{r['content'][:120]}...\""
                for r in rows[:8]
            ),
            "strength": 0.7,
        })

    return insights


def detect_session_length_vs_quality(conn: sqlite3.Connection) -> list[dict]:
    """Find if longer sessions have worse correction rates."""
    insights = []

    rows = conn.execute("""
        SELECT s.id, s.message_count, s.project, s.machine,
               (SELECT COUNT(*) FROM messages m
                WHERE m.session_id = s.id AND m.role = 'user'
                  AND m.content IS NOT NULL AND length(m.content) < 500
                  AND (m.content LIKE '%wrong%' OR m.content LIKE '%don''t%'
                       OR m.content LIKE '%actually%' OR m.content LIKE '%that''s not%')
               ) AS corrections
        FROM sessions s
        WHERE s.message_count >= 10
    """).fetchall()

    if len(rows) < 10:
        return insights

    short = [r for r in rows if r["message_count"] < 50]
    long = [r for r in rows if r["message_count"] >= 50]

    if short and long:
        short_rate = sum(r["corrections"] for r in short) / max(sum(r["message_count"] for r in short), 1)
        long_rate = sum(r["corrections"] for r in long) / max(sum(r["message_count"] for r in long), 1)

        if long_rate > short_rate * 1.5 and long_rate > 0:
            insights.append({
                "type": "session_length_quality",
                "title": f"Long sessions have {long_rate / max(short_rate, 0.001):.1f}x higher correction rate",
                "detail": f"Sessions <50 msgs: {short_rate * 100:.1f}% correction rate ({len(short)} sessions). "
                          f"Sessions 50+ msgs: {long_rate * 100:.1f}% correction rate ({len(long)} sessions). "
                          f"Quality degrades in longer sessions -- consider breaking them up.",
                "strength": 0.85,
            })

    return insights


def detect_repeated_questions(conn: sqlite3.Connection) -> list[dict]:
    """Find questions the user keeps asking across different sessions."""
    insights = []

    rows = conn.execute("""
        SELECT m.content, m.session_id, s.project, m.timestamp
        FROM messages m
        JOIN sessions s ON m.session_id = s.id
        WHERE m.role = 'user' AND m.content IS NOT NULL
          AND m.content LIKE '%?%'
          AND length(m.content) BETWEEN 20 AND 300
          AND m.type != 'history'
        ORDER BY m.timestamp
    """).fetchall()

    # Extract question signatures (lowered, stripped, first 80 chars)
    question_sigs: dict[str, list] = defaultdict(list)
    for r in rows:
        sig = r["content"].lower().strip()[:80]
        # Remove common prefixes
        for prefix in ["can you ", "could you ", "please ", "how do i ", "how to ", "what is "]:
            if sig.startswith(prefix):
                sig = sig[len(prefix):]
                break
        question_sigs[sig].append({
            "session_id": r["session_id"],
            "project": r["project"],
            "timestamp": r["timestamp"],
        })

    repeated = [(sig, entries) for sig, entries in question_sigs.items()
                if len(set(e["session_id"] for e in entries)) >= 3]
    repeated.sort(key=lambda x: -len(x[1]))

    if repeated[:5]:
        insights.append({
            "type": "repeated_questions",
            "title": f"{len(repeated)} questions asked across 3+ sessions",
            "detail": "Questions you keep asking (should be documented):\n" +
                      "\n".join(f"  - \"{sig[:80]}\" ({len(entries)} times)"
                               for sig, entries in repeated[:5]),
            "strength": 0.75,
        })

    return insights


def detect_time_of_day_patterns(conn: sqlite3.Connection) -> list[dict]:
    """Find time-of-day patterns in session quality."""
    insights = []

    rows = conn.execute("""
        SELECT s.id, s.started_at, s.message_count,
               (SELECT COUNT(*) FROM messages m
                WHERE m.session_id = s.id AND m.role = 'user'
                  AND m.content IS NOT NULL AND length(m.content) < 500
                  AND (m.content LIKE '%wrong%' OR m.content LIKE '%don''t%'
                       OR m.content LIKE '%actually%')
               ) AS corrections
        FROM sessions s
        WHERE s.started_at IS NOT NULL AND s.message_count >= 5
    """).fetchall()

    if len(rows) < 20:
        return insights

    # Group by hour
    by_hour: dict[int, list] = defaultdict(list)
    for r in rows:
        hour = datetime.fromtimestamp(r["started_at"], tz=timezone.utc).hour
        rate = r["corrections"] / max(r["message_count"], 1)
        by_hour[hour].append(rate)

    # Find best and worst hours
    hour_avg = {}
    for hour, rates in by_hour.items():
        if len(rates) >= 3:
            hour_avg[hour] = sum(rates) / len(rates)

    if len(hour_avg) >= 4:
        best = min(hour_avg, key=hour_avg.get)
        worst = max(hour_avg, key=hour_avg.get)
        if hour_avg[worst] > hour_avg[best] * 2:
            insights.append({
                "type": "time_of_day",
                "title": f"Best work at {best}:00, worst at {worst}:00 UTC",
                "detail": f"Sessions starting at {best}:00 UTC have "
                          f"{hour_avg[best] * 100:.1f}% correction rate "
                          f"({len(by_hour[best])} sessions). "
                          f"Sessions at {worst}:00 UTC have "
                          f"{hour_avg[worst] * 100:.1f}% correction rate "
                          f"({len(by_hour[worst])} sessions). "
                          f"That's {hour_avg[worst] / max(hour_avg[best], 0.001):.1f}x worse.",
                "strength": 0.8,
            })

    return insights


def format_insights(insights: list[dict]) -> str:
    """Format insights as markdown for inclusion in routine prompts."""
    if not insights:
        return "No cross-cutting insights detected."

    lines = [f"## Pre-Computed Insights ({len(insights)} found)\n"]
    for i, insight in enumerate(insights, 1):
        strength_bar = "!" * int(insight.get("strength", 0.5) * 5)
        lines.append(f"### {i}. {insight['title']} [{strength_bar}]")
        lines.append(f"*Type: {insight['type']}*\n")
        lines.append(insight["detail"])
        lines.append("")

    return "\n".join(lines)


def _short_project(project: str) -> str:
    """Shorten a project path for display."""
    if not project:
        return "(none)"
    parts = project.rstrip("/").split("/")
    return parts[-1] if parts else project
