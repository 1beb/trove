"""Routines: agentic analysis of conversation data.

Each routine:
1. Queries the trove-sync SQLite DB for raw material
2. Synthesizes findings (optionally via LLM)
3. Produces an artifact (markdown report)
4. Pushes metrics to Prometheus/Loki
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

REPORTS_DIR = Path.home() / ".trove-sync" / "reports"


@dataclass
class RoutineResult:
    """Result from running a routine."""
    name: str
    report: str  # markdown content
    metrics: dict[str, float] = field(default_factory=dict)
    artifacts: dict[str, str] = field(default_factory=dict)  # filename -> content
