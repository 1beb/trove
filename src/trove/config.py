"""Configuration loading from .env and config.toml."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

TROVE_DIR = Path.home() / ".trove"
DEFAULT_CLAUDE_DIR = Path.home() / ".claude"


@dataclass
class Machine:
    name: str
    user: str
    host: str
    claude_dir: str | None = None  # per-machine override; falls back to sync.claude_dir


@dataclass
class SyncConfig:
    interval_minutes: int = 15
    claude_dir: str = "~/.claude"

    @property
    def claude_path(self) -> Path:
        return Path(self.claude_dir).expanduser()


@dataclass
class ObservabilityConfig:
    metrics_port: int = 8000
    loki_url: str | None = None


@dataclass
class SearchConfig:
    default_limit: int = 20
    snippet_length: int = 200


@dataclass
class Config:
    self_name: str = ""
    personal_bent: str = ""
    machines: list[Machine] = field(default_factory=list)
    sync: SyncConfig = field(default_factory=SyncConfig)
    observability: ObservabilityConfig = field(default_factory=ObservabilityConfig)
    search: SearchConfig = field(default_factory=SearchConfig)

    @property
    def trove_dir(self) -> Path:
        return TROVE_DIR

    @property
    def db_path(self) -> Path:
        return TROVE_DIR / "db" / "trove.db"

    @property
    def ingest_dir(self) -> Path:
        return TROVE_DIR / "ingest"

    def remote_machines(self) -> list[Machine]:
        return [m for m in self.machines if m.name != self.self_name]


def load_config(trove_dir: Path | None = None) -> Config:
    """Load configuration from .env and config.toml."""
    trove_dir = trove_dir or TROVE_DIR

    # Load .env
    env_path = trove_dir / ".env"
    if env_path.exists():
        load_dotenv(env_path)

    # Load config.toml
    toml_path = trove_dir / "config.toml"
    raw: dict = {}
    if toml_path.exists():
        with open(toml_path, "rb") as f:
            raw = tomllib.load(f)

    # Build config
    sync_raw = raw.get("sync", {})
    obs_raw = raw.get("observability", {})
    search_raw = raw.get("search", {})

    machines = [
        Machine(
            name=m["name"], user=m["user"], host=m["host"],
            claude_dir=m.get("claude_dir"),
        )
        for m in raw.get("machines", [])
    ]

    obs = ObservabilityConfig(
        metrics_port=obs_raw.get("metrics_port", 8000),
        loki_url=os.environ.get("TROVE_LOKI_URL", obs_raw.get("loki_url")),
    )

    return Config(
        self_name=os.environ.get("TROVE_SELF", ""),
        personal_bent=os.environ.get("TROVE_PERSONAL_BENT", ""),
        machines=machines,
        sync=SyncConfig(
            interval_minutes=sync_raw.get("interval_minutes", 15),
            claude_dir=sync_raw.get("claude_dir", "~/.claude"),
        ),
        observability=obs,
        search=SearchConfig(
            default_limit=search_raw.get("default_limit", 20),
            snippet_length=search_raw.get("snippet_length", 200),
        ),
    )
