"""Shared project/run presentation, discovery, and workspace validation.

Used identically by the HTTP service and the MCP control server so both
transports enforce the same semantics from one implementation.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import tools_git
from .config import list_named_pipelines
from .store import RunStore
from .workspace import Workspace


def collect_branch_diff(row: dict[str, Any]) -> dict[str, Any]:
    """Branch diff for a stored run row (shared by service, MCP, CLI export).

    Raises ValueError when the run has no committed branch yet or the
    branch is unknown to the workspace.
    """
    integration = row.get("integration")
    if isinstance(integration, str):
        try:
            integration = json.loads(integration) if integration else None
        except Exception:
            integration = None
    branch = (integration or {}).get("branch")
    if not branch:
        raise ValueError(f"run {row.get('run_id', '?')} has no committed branch yet")
    ws = Workspace(row["workspace_dir"])
    return tools_git.branch_diff(ws, branch,
                                 base_ref=(integration or {}).get("base_commit") or "")


def resolved(path: str) -> str:
    return str(Path(path).expanduser().resolve())


def project_id(path: str) -> str:
    """Stable id for a project: first 12 hex of sha1 of its resolved absolute path."""
    return hashlib.sha1(resolved(path).encode()).hexdigest()[:12]


def present_run(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key in ("phase_history", "plan", "test_report", "review", "integration"):
        try:
            out[key] = json.loads(out[key]) if out.get(key) else ([] if key == "phase_history" else None)
        except Exception:
            pass
    out["truncated"] = bool(out.get("truncated"))
    if out.get("workspace_dir"):
        out["project_id"] = project_id(out["workspace_dir"])
    return out


def present_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": row["run_id"], "task": row["task"], "workspace_dir": row["workspace_dir"],
        "project_id": project_id(row["workspace_dir"]) if row.get("workspace_dir") else None,
        "outcome": row["outcome"], "phase": row["phase"], "iterations": row["iterations"],
        "error": row["error"], "created_at": row["created_at"], "finished_at": row["finished_at"],
        "started_at": row.get("started_at"),
        "current_step": row.get("current_step") or "",
        "current_step_started_at": row.get("current_step_started_at"),
    }


def validate_workspace(raw: str, roots: list[str]) -> Workspace:
    """Exists + git repo + (when configured) inside an allowed root. Raises ValueError."""
    try:
        ws = Workspace(raw)
    except ValueError:
        raise ValueError(f"invalid workspace: {raw} (does not exist)")
    if not ws.is_git_repo():
        raise ValueError(f"invalid workspace: {raw} (not a git repository)")
    if roots and not any(str(ws.root) == r or str(ws.root).startswith(r + "/") for r in roots):
        raise ValueError(f"workspace outside allowed roots: {ws.root}")
    return ws


def scan_project_paths(roots: list[str], max_results: int = 200) -> set[str]:
    """Git repos found under *roots* up to depth 2 (root, children, grandchildren)."""
    found: set[str] = set()
    for raw in roots:
        root = Path(raw).expanduser().resolve()
        if not root.is_dir():
            continue
        candidates = [root]
        try:
            children = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
        except OSError:
            continue
        candidates += children
        for child in children:
            try:
                candidates += sorted(p for p in child.iterdir()
                                     if p.is_dir() and not p.name.startswith("."))
            except OSError:
                continue
        for cand in candidates:
            if len(found) >= max_results:
                return found
            if (cand / ".git").exists():
                found.add(str(cand.resolve()))
    return found


def worktree_flags(p: Path) -> tuple[bool, bool, str]:
    """(supported, default, base_branch) from the project's pipeline [project] section.

    Parses only that table: a full pipeline load would also read/inline all
    prompt and skill files for every project on every listing request.
    """
    dir_cfg = p / ".devswarm" / "pipeline.toml"
    file_cfg = p / "devswarm.toml"
    candidate = dir_cfg if dir_cfg.is_file() else (file_cfg if file_cfg.is_file() else None)
    if candidate is None:
        return True, False, ""
    try:
        import tomllib

        data = tomllib.loads(candidate.read_text())
        section = data.get("project") or {}
        if not isinstance(section, dict):
            return True, False, ""
        return (bool(section.get("worktree_supported", True)),
                bool(section.get("worktree_default", False)),
                str(section.get("base_branch") or ""))
    except Exception:
        return True, False, ""


def summarize_projects(store: RunStore, roots: list[str],
                       scan_paths: set[str] | None = None) -> list[dict[str, Any]]:
    """Merge scan discoveries with fresh history-derived projects, sorted by last activity."""
    paths: set[str] = set(scan_project_paths(roots) if scan_paths is None else scan_paths) if roots else set()
    stats_by_ws = store.workspace_stats()
    for wd in stats_by_ws:
        paths.add(resolved(wd))
    by_ws: dict[str, dict[str, Any]] = {}
    for wd, entry in stats_by_ws.items():
        by_ws[resolved(wd)] = entry
    out: list[dict[str, Any]] = []
    for path in sorted(paths):
        p = Path(path)
        exists = p.is_dir()
        dir_cfg = p / ".devswarm" / "pipeline.toml"
        file_cfg = p / "devswarm.toml"
        if exists and dir_cfg.is_file():
            config_source, has_config = f"project:{dir_cfg}", True
        elif exists and file_cfg.is_file():
            config_source, has_config = f"project:{file_cfg}", True
        else:
            config_source, has_config = "default", False
        entry = by_ws.get(path)
        wt_supported, wt_default, wt_base = worktree_flags(p)
        out.append({
            "id": project_id(path),
            "name": p.name or path,
            "path": path,
            "in_allowlist": bool(roots) and any(path == r or path.startswith(r + "/") for r in roots),
            "missing": not exists,
            "has_config": has_config,
            "config_source": config_source,
            "runs": entry["runs"] if entry else 0,
            "active": bool(entry and entry["active"]),
            "pipelines": list_named_pipelines(p) if exists else [],
            "worktree_supported": wt_supported,
            "worktree_default": wt_default,
            "base_branch": wt_base,
            "last_outcome": entry["last_outcome"] if entry else None,
            "last_at": entry["last_at"] if entry else None,
        })
    with_runs = sorted([x for x in out if x["runs"]], key=lambda x: x["last_at"] or "", reverse=True)
    zero = sorted([x for x in out if not x["runs"]], key=lambda x: (x["name"], x["path"]))
    return with_runs + zero


def project_component_files(workspace_dir: str, cap_chars: int = 20000) -> list[dict[str, Any]]:
    """Config component files of a project (pipeline, prompts, skills, named pipelines).

    Contents are redacted and capped; .env and other non-config files are
    never included.
    """
    from .observability import redact

    root = Path(workspace_dir)
    candidates: list[Path] = []
    single = root / "devswarm.toml"
    if single.is_file():
        candidates.append(single)
    devswarm = root / ".devswarm"
    if devswarm.is_dir():
        main = devswarm / "pipeline.toml"
        if main.is_file():
            candidates.append(main)
        candidates += sorted((devswarm / "agents").glob("*.md")) if (devswarm / "agents").is_dir() else []
        skills_dir = devswarm / "skills"
        if skills_dir.is_dir():
            candidates += sorted(skills_dir.glob("*/SKILL.md"))
        pipes = devswarm / "pipelines"
        if pipes.is_dir():
            candidates += sorted(pipes.glob("*.toml"))
    candidates += sorted(root.glob("*.pipeline.toml")) if root.is_dir() else []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in candidates:
        if not path.is_file() or str(path) in seen:
            continue
        seen.add(str(path))
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")[:cap_chars]
        except OSError:
            continue
        try:
            rel = str(path.relative_to(root))
        except ValueError:
            rel = path.name
        out.append({"path": rel, "content": redact(content)})
    return out
