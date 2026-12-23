"""Project memory: a bounded digest of recent terminal runs for one workspace.

Derived at submit time from the run store (never hand-edited, never carried
across workspaces). Injected into planner input and the coder brief only.
"""

from __future__ import annotations

import json
from pathlib import Path

from .observability import redact
from .store import RunStore

DIGEST_BUDGET = 2000
ENTRY_BUDGET = 260
DEFAULT_LIMIT = 5


def _entry(row: dict) -> str:
    date = (row.get("created_at") or "")[:10]
    outcome = row.get("outcome") or "?"
    task = (row.get("task") or "").replace("\n", " ")[:80]
    detail = ""
    err = (row.get("error") or "").strip()
    if err:
        detail = f" | {err[:160]}"
    else:
        raw = row.get("review")
        try:
            rev = json.loads(raw) if isinstance(raw, str) and raw else (raw or {})
        except Exception:
            rev = {}
        if isinstance(rev, dict) and rev.get("comments"):
            detail = f" | review: {str(rev['comments'])[:120]}"
    return f"- {date} {outcome} task={task!r}{detail}"[:ENTRY_BUDGET]


def build_digest(store: RunStore, workspace_dir: str, limit: int = DEFAULT_LIMIT,
                 budget: int = DIGEST_BUDGET, task: str = "") -> str:
    """Digest of recent terminal runs + recalled project memory (redacted, capped)."""
    resolved = str(Path(workspace_dir).expanduser().resolve())
    try:
        rows = store.list_runs_filtered(workspace_exact=resolved, limit=100)
    except Exception:
        return ""
    terminal = [r for r in rows if r.get("outcome") not in ("RUNNING", "QUEUED")][:limit]
    parts: list[str] = [_entry(r) for r in terminal]
    try:
        entries = (store.search_memory(resolved, task, limit=5) if task
                   else store.list_memory(resolved, limit=3))
    except Exception:
        entries = []
    if entries:
        mem_lines = "\n".join(
            f"- {str(e.get('content') or '')[:200]}" for e in entries)
        parts.append("Project memory:\n" + mem_lines[:800])
    if not parts:
        return ""
    text = redact("\n".join(parts))
    return text[:budget]


def digest_from_db(db_path: str | Path, workspace_dir: str, task: str = "") -> str:
    """Digest from an existing store file (CLI --db opt-in); missing file = no memory."""
    p = Path(db_path).expanduser()
    if not p.is_file():
        return ""
    return build_digest(RunStore(p), workspace_dir, task=task)
