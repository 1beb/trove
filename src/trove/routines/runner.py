"""Routine runner: extracts data, builds prompt, runs via claude/opencode, saves report."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from ..config import load_config
from ..db import get_connection, init_db
from ..loki import log_sync_event
from . import REPORTS_DIR, RoutineResult
from .snapshots import SNAPSHOTS


def run_snapshot(
    name: str,
    agent: str = "claude",
    agent_args: list[str] | None = None,
    dry_run: bool = False,
) -> RoutineResult:
    """Run a snapshot routine.

    Args:
        name: Snapshot name (e.g., "technical-identity")
        agent: "claude" or "opencode" or path to agent binary
        agent_args: Additional args to pass to the agent
        dry_run: If True, print the prompt but don't run the agent

    Returns:
        RoutineResult with report content and metrics
    """
    if name not in SNAPSHOTS:
        available = ", ".join(sorted(SNAPSHOTS.keys()))
        return RoutineResult(
            name=name,
            report=f"Unknown snapshot: {name}. Available: {available}",
            metrics={"error": 1},
        )

    cfg = load_config()
    conn = init_db(cfg.db_path)

    # Extract data and build prompt
    start = time.time()
    snapshot_fn = SNAPSHOTS[name]
    result = snapshot_fn(conn)

    # Inject pre-computed cross-cutting insights into every prompt
    from .connections import detect_all, format_insights
    insights = detect_all(conn)
    insights_md = format_insights(insights)
    extraction_time = time.time() - start
    conn.close()

    prompt = result["prompt"]
    if insights:
        prompt += (
            "\n\n---\n\n"
            "## Pre-Computed Cross-Cutting Insights\n\n"
            "The following patterns were detected automatically from the raw data. "
            "These are connections the user would not notice themselves. "
            "Integrate these into your analysis where relevant -- they are evidence-based, "
            "not speculation.\n\n"
            f"{insights_md}"
        )
    output_path = Path(result["output_path"])
    data_summary = result["data_summary"]

    if dry_run:
        return RoutineResult(
            name=name,
            report=prompt,
            metrics={
                "extraction_seconds": round(extraction_time, 2),
                **{f"data_{k}": v for k, v in data_summary.items()},
            },
        )

    # Run the agent
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Inject personal_bent if configured
    if cfg.personal_bent:
        prompt += (
            "\n\n---\n\n"
            "## Personal Lens\n\n"
            "The user has requested that all analysis be framed through this lens:\n\n"
            f"> {cfg.personal_bent}\n\n"
            "Apply this perspective throughout your report. Every section should "
            "connect back to this framing where relevant."
        )

    agent_prompt = (
        f"{prompt}\n\n---\n\n"
        "## Instructions\n\n"
        "Save your complete report as markdown. Be thorough and specific.\n\n"
        "**IMPORTANT: Use web search to verify your recommendations.** When you suggest "
        "a GitHub repo, search for it and confirm it exists with current stars/activity. "
        "When you suggest a course, verify it's still available. When you name a paper, "
        "confirm the title and authors. When you recommend a tool, check if it's maintained. "
        "Do NOT hallucinate URLs, repos, or resources. If you can't verify something, "
        "say so explicitly rather than inventing it."
    )

    cmd = _build_agent_command(agent, agent_prompt, agent_args)

    print(f"Running {name} via {agent}...", file=sys.stderr)
    agent_start = time.time()

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,  # 10 min max
        )
        agent_time = time.time() - agent_start
        report = proc.stdout or proc.stderr or "No output from agent"
    except subprocess.TimeoutExpired:
        agent_time = time.time() - agent_start
        report = "Agent timed out after 600 seconds"
    except FileNotFoundError:
        agent_time = 0
        report = f"Agent binary not found: {agent}"

    # Save report
    output_path.write_text(report)
    print(f"Report saved to {output_path}", file=sys.stderr)

    # Build metrics
    metrics = {
        "extraction_seconds": round(extraction_time, 2),
        "agent_seconds": round(agent_time, 2),
        "report_length": len(report),
        **{f"data_{k}": v for k, v in data_summary.items()},
    }

    # Push to Loki if configured
    loki_url = cfg.observability.loki_url
    if loki_url:
        log_sync_event(loki_url, cfg.self_name or "local", "routine_complete", {
            "routine": name,
            "metrics": metrics,
        })

    return RoutineResult(
        name=name,
        report=report,
        metrics=metrics,
        artifacts={output_path.name: report},
    )


def _build_agent_command(
    agent: str,
    prompt: str,
    extra_args: list[str] | None = None,
) -> list[str]:
    """Build the command to run an agent with a prompt."""
    if agent == "claude":
        cmd = ["claude", "-p", prompt, "--output-format", "text"]
    elif agent == "opencode":
        cmd = ["opencode", "-p", prompt]
    else:
        # Custom agent binary
        cmd = [agent, "-p", prompt]

    if extra_args:
        cmd.extend(extra_args)

    return cmd


def list_snapshots() -> list[dict]:
    """List available snapshots with descriptions."""
    descriptions = {
        "technical-identity": "Engineering temperament, knowledge topology, AI collaboration style, personality traits",
        "pain-points": "Frustration tracker, recurring struggles, assumption audit, CLAUDE.md recommendations",
        "opportunity-space": "Knowledge gaps, solution landscape, stalled ambitions, cross-pollination",
        "productivity-profile": "CLAUDE.md rules, delegation opportunities, cost analysis, efficiency patterns",
        "daily-digest": "Yesterday's work, unfinished threads, connections, today's suggestion",
        "cross-disciplinary": "Ideas from outside your expertise: adjacent fields, distant fields, humanities, experiments",
        "decision-audit": "The 5 worst decisions, anti-patterns, hidden costs, decision rules",
        "unfinished-business": "Deferred tasks, abandoned projects, implicit TODOs, priority stack",
        "knowledge-graph": "Entity extraction, relationship map, knowledge domains, missing connections",
        "serendipity": "Unexpected connections between projects, meta-patterns, collision experiments",
        "mentorship": "10 commandments, toolkit wisdom, process advice, letter from future self",
        "energy-map": "Energy sources vs drains, flow indicators, career signal, optimal routine",
        "collaboration-fingerprint": "Interaction archetype, trust level, feedback style, AI config recommendations",
        "solution-landscape": "Existing solutions for your problems: repos, papers, products, people to follow",
    }
    return [
        {"name": name, "description": descriptions.get(name, "")}
        for name in sorted(SNAPSHOTS.keys())
    ]
