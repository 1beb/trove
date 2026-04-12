"""Profile export, import, and diff for Claude Code configurations."""

from __future__ import annotations

import copy
import io
import json
import tarfile
import tempfile
from datetime import datetime, timezone
from difflib import unified_diff
from pathlib import Path


def _strip_permissions(obj: dict) -> dict:
    """Return a copy of *obj* with 'permissions' keys removed at every level."""
    out = {}
    for key, value in obj.items():
        if key == "permissions":
            continue
        if isinstance(value, dict):
            out[key] = _strip_permissions(value)
        elif isinstance(value, list):
            out[key] = [
                _strip_permissions(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            out[key] = value
    return out


def _extract_plugin_refs(plugins: list[dict]) -> list[dict]:
    """Keep only marketplace, plugin name, and version from each plugin entry."""
    refs = []
    for plugin in plugins:
        ref: dict = {}
        for key in ("marketplace", "name", "plugin", "version"):
            if key in plugin:
                ref[key] = plugin[key]
        if ref:
            refs.append(ref)
    return refs


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def export_profile(
    name: str,
    claude_dir: Path = Path.home() / ".claude",
    output_dir: Path | None = None,
) -> Path:
    """Package a Claude Code profile into a .trove-profile.tar.gz bundle.

    Collects:
    - settings.json (with permissions stripped)
    - CLAUDE.md (if present)
    - hooks from settings.json
    - installed_plugins.json refs

    Returns the path to the created tarball.
    """
    claude_dir = Path(claude_dir)
    output_dir = Path(output_dir) if output_dir else Path.cwd()
    output_dir.mkdir(parents=True, exist_ok=True)

    components: list[dict] = []

    # -- settings.json --
    settings_path = claude_dir / "settings.json"
    settings: dict = {}
    hooks: dict = {}

    if settings_path.exists():
        with open(settings_path) as f:
            raw_settings = json.load(f)

        settings = _strip_permissions(raw_settings)
        hooks = settings.pop("hooks", {})

        components.append({"type": "settings", "file": "settings.json"})

    # -- hooks --
    if hooks:
        components.append({"type": "hooks", "file": "hooks.json"})

    # -- CLAUDE.md --
    claude_md_path = claude_dir / "CLAUDE.md"
    claude_md_content: str | None = None
    if claude_md_path.exists():
        claude_md_content = claude_md_path.read_text()
        components.append({"type": "claude_md", "file": "CLAUDE.md"})

    # -- installed plugins --
    plugins_path = claude_dir / "plugins" / "installed_plugins.json"
    plugin_refs: list[dict] = []
    if plugins_path.exists():
        with open(plugins_path) as f:
            raw_plugins = json.load(f)
        if isinstance(raw_plugins, list):
            plugin_refs = _extract_plugin_refs(raw_plugins)
        if plugin_refs:
            components.append({"type": "plugins", "file": "plugins.json"})

    # -- manifest --
    manifest = {
        "name": name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "components": components,
    }

    # -- build tarball --
    tarball_path = output_dir / f"{name}.trove-profile.tar.gz"

    with tarfile.open(tarball_path, "w:gz") as tar:
        _add_json(tar, "manifest.json", manifest)

        if settings:
            _add_json(tar, "settings.json", settings)

        if hooks:
            _add_json(tar, "hooks.json", hooks)

        if claude_md_content is not None:
            _add_text(tar, "CLAUDE.md", claude_md_content)

        if plugin_refs:
            _add_json(tar, "plugins.json", plugin_refs)

    return tarball_path


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def import_profile(
    bundle_path: Path,
    claude_dir: Path = Path.home() / ".claude",
    dry_run: bool = False,
) -> dict:
    """Import a .trove-profile.tar.gz bundle into the local Claude dir.

    When *dry_run* is True, no files are changed; instead the return dict
    describes what *would* change.

    Returns a summary dict with keys like ``settings``, ``hooks``,
    ``claude_md``, ``plugins``.
    """
    bundle_path = Path(bundle_path)
    claude_dir = Path(claude_dir)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with tarfile.open(bundle_path, "r:gz") as tar:
            tar.extractall(tmp_path, filter="data")

        manifest = _read_json(tmp_path / "manifest.json")
        component_types = {c["type"] for c in manifest.get("components", [])}

        summary: dict = {"name": manifest.get("name", ""), "changes": {}}

        # --- settings ---
        if "settings" in component_types:
            bundle_settings = _read_json(tmp_path / "settings.json")
            summary["changes"]["settings"] = _handle_settings(
                bundle_settings, claude_dir, dry_run
            )

        # --- hooks ---
        if "hooks" in component_types:
            bundle_hooks = _read_json(tmp_path / "hooks.json")
            summary["changes"]["hooks"] = _handle_hooks(
                bundle_hooks, claude_dir, dry_run
            )

        # --- CLAUDE.md ---
        if "claude_md" in component_types:
            bundle_md = (tmp_path / "CLAUDE.md").read_text()
            summary["changes"]["claude_md"] = _handle_claude_md(
                bundle_md, claude_dir, dry_run
            )

        # --- plugins ---
        if "plugins" in component_types:
            bundle_plugins = _read_json(tmp_path / "plugins.json")
            summary["changes"]["plugins"] = _handle_plugins(
                bundle_plugins, claude_dir, dry_run
            )

    return summary


def _handle_settings(bundle_settings: dict, claude_dir: Path, dry_run: bool) -> dict:
    """Merge settings additively. New keys are added; conflicts are reported."""
    settings_path = claude_dir / "settings.json"
    existing: dict = {}
    if settings_path.exists():
        with open(settings_path) as f:
            existing = json.load(f)

    added: list[str] = []
    conflicts: list[str] = []

    for key, value in bundle_settings.items():
        if key not in existing:
            added.append(key)
            if not dry_run:
                existing[key] = value
        elif existing[key] != value:
            conflicts.append(key)

    if not dry_run and added:
        claude_dir.mkdir(parents=True, exist_ok=True)
        with open(settings_path, "w") as f:
            json.dump(existing, f, indent=2)
            f.write("\n")

    return {"added": added, "conflicts": conflicts}


def _handle_hooks(bundle_hooks: dict, claude_dir: Path, dry_run: bool) -> dict:
    """Merge hooks into settings.json."""
    settings_path = claude_dir / "settings.json"
    existing: dict = {}
    if settings_path.exists():
        with open(settings_path) as f:
            existing = json.load(f)

    current_hooks = existing.get("hooks", {})
    added: list[str] = []
    conflicts: list[str] = []

    for event, hook_list in bundle_hooks.items():
        if event not in current_hooks:
            added.append(event)
            if not dry_run:
                current_hooks[event] = hook_list
        elif current_hooks[event] != hook_list:
            conflicts.append(event)

    if not dry_run and added:
        existing["hooks"] = current_hooks
        claude_dir.mkdir(parents=True, exist_ok=True)
        with open(settings_path, "w") as f:
            json.dump(existing, f, indent=2)
            f.write("\n")

    return {"added": added, "conflicts": conflicts}


def _handle_claude_md(bundle_md: str, claude_dir: Path, dry_run: bool) -> dict:
    """Copy CLAUDE.md, reporting whether the file already exists."""
    md_path = claude_dir / "CLAUDE.md"
    exists = md_path.exists()
    current_content = md_path.read_text() if exists else ""
    changed = current_content != bundle_md

    if dry_run:
        return {
            "exists": exists,
            "changed": changed,
            "diff": _text_diff("current CLAUDE.md", "bundle CLAUDE.md",
                               current_content, bundle_md) if changed else "",
        }

    if changed:
        claude_dir.mkdir(parents=True, exist_ok=True)
        md_path.write_text(bundle_md)

    return {"exists": exists, "changed": changed, "written": changed}


def _handle_plugins(bundle_plugins: list[dict], claude_dir: Path, dry_run: bool) -> dict:
    """Report which plugins need manual install."""
    plugins_path = claude_dir / "plugins" / "installed_plugins.json"
    installed: list[dict] = []
    if plugins_path.exists():
        with open(plugins_path) as f:
            installed = json.load(f)

    installed_names = {p.get("name", p.get("plugin", "")) for p in installed}
    bundle_names = {p.get("name", p.get("plugin", "")) for p in bundle_plugins}

    already_installed = installed_names & bundle_names
    needs_install = bundle_names - installed_names

    return {
        "already_installed": sorted(already_installed),
        "needs_install": sorted(needs_install),
        "bundle_plugins": bundle_plugins,
    }


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------

def diff_profile(
    bundle_path: Path,
    claude_dir: Path = Path.home() / ".claude",
) -> str:
    """Show differences between a profile bundle and the current setup.

    Returns a human-readable diff string.
    """
    bundle_path = Path(bundle_path)
    claude_dir = Path(claude_dir)
    sections: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        with tarfile.open(bundle_path, "r:gz") as tar:
            tar.extractall(tmp_path, filter="data")

        manifest = _read_json(tmp_path / "manifest.json")
        component_types = {c["type"] for c in manifest.get("components", [])}

        sections.append(f"Profile: {manifest.get('name', '?')}")
        sections.append(f"Created: {manifest.get('created_at', '?')}")
        sections.append("")

        # --- settings ---
        if "settings" in component_types:
            bundle_settings = _read_json(tmp_path / "settings.json")
            current_settings = _read_current_settings(claude_dir)
            diff = _json_diff("settings.json", current_settings, bundle_settings)
            if diff:
                sections.append("=== settings.json ===")
                sections.append(diff)
            else:
                sections.append("=== settings.json === (no differences)")
            sections.append("")

        # --- hooks ---
        if "hooks" in component_types:
            bundle_hooks = _read_json(tmp_path / "hooks.json")
            current_hooks = _read_current_settings(claude_dir).get("hooks", {})
            diff = _json_diff("hooks", current_hooks, bundle_hooks)
            if diff:
                sections.append("=== hooks ===")
                sections.append(diff)
            else:
                sections.append("=== hooks === (no differences)")
            sections.append("")

        # --- CLAUDE.md ---
        if "claude_md" in component_types:
            bundle_md = (tmp_path / "CLAUDE.md").read_text()
            md_path = claude_dir / "CLAUDE.md"
            current_md = md_path.read_text() if md_path.exists() else ""
            diff = _text_diff("current CLAUDE.md", "bundle CLAUDE.md",
                              current_md, bundle_md)
            if diff:
                sections.append("=== CLAUDE.md ===")
                sections.append(diff)
            else:
                sections.append("=== CLAUDE.md === (no differences)")
            sections.append("")

        # --- plugins ---
        if "plugins" in component_types:
            bundle_plugins = _read_json(tmp_path / "plugins.json")
            plugins_path = claude_dir / "plugins" / "installed_plugins.json"
            installed: list[dict] = []
            if plugins_path.exists():
                with open(plugins_path) as f:
                    installed = json.load(f)

            installed_names = {p.get("name", p.get("plugin", "")) for p in installed}
            bundle_names = {p.get("name", p.get("plugin", "")) for p in bundle_plugins}

            new_plugins = sorted(bundle_names - installed_names)
            common = sorted(bundle_names & installed_names)

            sections.append("=== plugins ===")
            if new_plugins:
                sections.append(f"  Needs install: {', '.join(new_plugins)}")
            if common:
                sections.append(f"  Already installed: {', '.join(common)}")
            if not new_plugins and not common:
                sections.append("  (no plugin references in bundle)")
            sections.append("")

    return "\n".join(sections)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _add_json(tar: tarfile.TarFile, name: str, data: dict | list) -> None:
    """Add a JSON-serialised object as a file inside the tarball."""
    content = json.dumps(data, indent=2).encode()
    info = tarfile.TarInfo(name=name)
    info.size = len(content)
    tar.addfile(info, io.BytesIO(content))


def _add_text(tar: tarfile.TarFile, name: str, text: str) -> None:
    """Add a text string as a file inside the tarball."""
    content = text.encode()
    info = tarfile.TarInfo(name=name)
    info.size = len(content)
    tar.addfile(info, io.BytesIO(content))


def _read_json(path: Path) -> dict | list:
    with open(path) as f:
        return json.load(f)


def _read_current_settings(claude_dir: Path) -> dict:
    settings_path = claude_dir / "settings.json"
    if not settings_path.exists():
        return {}
    with open(settings_path) as f:
        return json.load(f)


def _json_diff(label: str, current: dict | list, bundle: dict | list) -> str:
    """Unified diff between two JSON structures."""
    current_lines = json.dumps(current, indent=2, sort_keys=True).splitlines(keepends=True)
    bundle_lines = json.dumps(bundle, indent=2, sort_keys=True).splitlines(keepends=True)
    diff = unified_diff(current_lines, bundle_lines,
                        fromfile=f"current {label}", tofile=f"bundle {label}")
    return "".join(diff)


def _text_diff(from_label: str, to_label: str, current: str, bundle: str) -> str:
    """Unified diff between two text strings."""
    diff = unified_diff(
        current.splitlines(keepends=True),
        bundle.splitlines(keepends=True),
        fromfile=from_label,
        tofile=to_label,
    )
    return "".join(diff)
