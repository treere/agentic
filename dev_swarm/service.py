"""HTTP service: async submit, run queries, live SSE event stream."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import observability
from .config import PipelineConfig, load_pipeline
from .executor import Executor
from .models import RunConfig
from .orchestrator import WorkspaceBusyError
from .store import RunStore
from .workspace import Workspace

UI_DIR = Path(__file__).parent / "ui"

_current_store: RunStore | None = None


def _sink(run_id: str, kind: str, payload: dict[str, Any]) -> None:
    if _current_store is not None:
        _current_store.append_event(run_id, kind, payload)


observability.add_event_sink(_sink)


class SubmitRequest(BaseModel):
    task: str = Field(min_length=1)
    workspace_dir: str = Field(min_length=1)
    max_iterations: int = 3
    max_tokens: int = 0
    command_timeout: float = 120.0
    allow_push: bool = False
    open_pr: bool = False
    worktree: bool = False
    base_branch: str = ""
    model: str | None = None


def _present_run(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    for key in ("phase_history", "plan", "test_report", "review", "integration"):
        try:
            out[key] = json.loads(out[key]) if out.get(key) else ([] if key == "phase_history" else None)
        except Exception:
            pass
    out["truncated"] = bool(out.get("truncated"))
    return out


def _present_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": row["run_id"], "task": row["task"], "workspace_dir": row["workspace_dir"],
        "project_id": _project_id(row["workspace_dir"]) if row.get("workspace_dir") else None,
        "outcome": row["outcome"], "phase": row["phase"], "iterations": row["iterations"],
        "error": row["error"], "created_at": row["created_at"], "finished_at": row["finished_at"],
    }


def _project_id(path: str) -> str:
    """Stable id for a project: first 12 hex of sha1 of its resolved absolute path."""
    import hashlib

    resolved = str(Path(path).expanduser().resolve())
    return hashlib.sha1(resolved.encode()).hexdigest()[:12]


def _resolved(path: str) -> str:
    return str(Path(path).expanduser().resolve())


def _scan_project_paths(roots: list[str], max_results: int = 200) -> set[str]:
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


def create_app(store_path: str | Path = ".dev_swarm.db", pool_size: int = 4,
               config_path: str | None = None,
               allowed_roots: list[str] | None = None) -> FastAPI:
    global _current_store
    store = RunStore(store_path)
    _current_store = store
    # No config_path -> pipeline=None: resolved per submit (workspace file or default).
    pipeline = None
    source = "default"
    if config_path:
        try:
            pipeline = load_pipeline(config_path, source=config_path)
        except ValueError as exc:
            raise RuntimeError(f"invalid pipeline config: {exc}") from exc
        source = f"explicit:{config_path}"
    roots = [str(Path(r).expanduser().resolve()) for r in (allowed_roots or [])]
    if roots:
        print(f"workspace allowlist: {', '.join(roots)}")
    else:
        print("WARNING: no --allowed-root configured; POST /runs accepts any local path")
    if config_path:
        print(f"server pipeline override: {config_path} (wins over workspace devswarm.toml)")
    executor = Executor(store, pool_size=pool_size, pipeline=pipeline,
                        pipeline_source=source)
    app = FastAPI(title="dev-swarm", version="0.1.0")
    app.state.executor = executor
    app.state.store = store
    # scan cache: paths only (summaries/counts stay fresh); history merged per request
    app.state._scan_cache: dict[str, Any] = {"at": 0.0, "paths": set()}

    def _check_workspace(raw: str) -> Workspace:
        try:
            ws = Workspace(raw)
        except ValueError:
            raise HTTPException(422, f"invalid workspace: {raw} (does not exist)")
        if not ws.is_git_repo():
            raise HTTPException(422, f"invalid workspace: {raw} (not a git repository)")
        if roots and not any(str(ws.root) == r or str(ws.root).startswith(r + "/") for r in roots):
            raise HTTPException(422, f"workspace outside allowed roots: {ws.root}")
        return ws

    @app.post("/runs", status_code=202)
    def submit_run(req: SubmitRequest) -> dict[str, str]:
        ws = _check_workspace(req.workspace_dir)
        config = RunConfig(
            max_iterations=req.max_iterations, max_tokens=req.max_tokens,
            command_timeout=req.command_timeout,
            allow_push=req.allow_push, open_pr=req.open_pr, worktree=req.worktree,
            base_branch=req.base_branch,
            model=req.model,
        )
        try:
            run_id = executor.submit(req.task, str(ws.root), config, request=req.model_dump())
        except WorkspaceBusyError as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            # broken workspace devswarm.toml (path + reason in message)
            raise HTTPException(422, str(exc))
        return {"run_id": run_id}

    @app.post("/runs/{run_id}/retry", status_code=202)
    def retry_run(run_id: str) -> dict[str, str]:
        if store.get_run(run_id) is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        stored = store.get_request(run_id)
        if stored is None:
            raise HTTPException(422, f"no stored submit parameters for run {run_id}")
        try:
            _check_workspace(stored["workspace_dir"])
            new_id = executor.resubmit(run_id)
        except WorkspaceBusyError as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        return {"run_id": new_id}

    @app.get("/runs")
    def list_runs(workspace: str | None = None) -> list[dict[str, Any]]:
        if workspace:
            rows = store.list_runs_filtered(workspace_exact=_resolved(workspace), limit=100000)
        else:
            rows = store.list_runs()
        return [_present_summary(r) for r in rows]

    @app.get("/runs/events")
    async def stream_runs(workspace: str | None = None) -> StreamingResponse:
        """Single multiplexed stream for the runs list: one quiet connection.

        Emits the full list immediately, then re-emits only when it changes
        (plus heartbeats). Replaces client-side polling of GET /runs.
        Optional `workspace` scopes the stream to one project.
        """
        return StreamingResponse(_runs_feed(store, workspace=_resolved(workspace) if workspace else None),
                                 media_type="text/event-stream")

    @app.get("/projects")
    def list_projects() -> list[dict[str, Any]]:
        return _projects_summary(app, store, roots)

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        row["active"] = executor.is_active(run_id)
        row["project_id"] = _project_id(row["workspace_dir"]) if row.get("workspace_dir") else None
        return _present_run(row)

    @app.get("/runs/{run_id}/events")
    async def stream_events(run_id: str) -> StreamingResponse:
        if store.get_run(run_id) is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        return StreamingResponse(_event_stream(store, run_id), media_type="text/event-stream")

    @app.delete("/runs/{run_id}", status_code=202)
    def cancel_run(run_id: str) -> dict[str, Any]:
        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        if row["outcome"] != "RUNNING":
            raise HTTPException(409, f"run {run_id} already terminal ({row['outcome']})")
        if executor.cancel(run_id):
            return {"run_id": run_id, "status": "cancelling"}
        # Stale RUNNING row with no live worker (e.g. after a restart): close it.
        store.append_event(run_id, "cancelled", {"note": "no live worker; marked stale"})
        store.update_run(run_id, {"outcome": "CANCELLED", "phase": "cancelled",
                                  "error": "cancelled while not active (stale run)"})
        return {"run_id": run_id, "status": "cancelled"}

    @app.get("/runs/{run_id}/diff")
    def run_diff(run_id: str) -> dict[str, Any]:
        from . import tools_git

        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        try:
            integration = json.loads(row["integration"]) if row.get("integration") else None
        except Exception:
            integration = None
        branch = (integration or {}).get("branch")
        if not branch:
            raise HTTPException(409, f"run {run_id} has no committed branch yet")
        try:
            ws = Workspace(row["workspace_dir"])
            return tools_git.branch_diff(ws, branch)
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(UI_DIR / "index.html")

    @app.get("/styles.css")
    def styles() -> FileResponse:
        return FileResponse(UI_DIR / "styles.css", media_type="text/css")

    @app.get("/app.js")
    def app_js() -> FileResponse:
        return FileResponse(UI_DIR / "app.js", media_type="application/javascript")

    return app


def _runs_snapshot(store: RunStore, workspace: str | None = None) -> list[dict[str, Any]]:
    if workspace:
        rows = store.list_runs_filtered(workspace_exact=workspace, limit=100000)
    else:
        rows = store.list_runs()
    return [_present_summary(r) for r in rows]


def _worktree_flags(p: Path) -> tuple[bool, bool, str]:
    """(supported, default) from the project's pipeline [project] section; defaults on errors."""
    dir_cfg = p / ".devswarm" / "pipeline.toml"
    file_cfg = p / "devswarm.toml"
    candidate = (p / ".devswarm") if dir_cfg.is_file() else (file_cfg if file_cfg.is_file() else None)
    if candidate is None:
        return True, False, ""
    try:
        cfg = load_pipeline(candidate)
        return (bool(cfg.project.worktree_supported), bool(cfg.project.worktree_default),
                cfg.project.base_branch or "")
    except Exception:
        return True, False, ""


def _projects_summary(app: FastAPI, store: RunStore, roots: list[str]) -> list[dict[str, Any]]:
    """Merge scan discoveries (cached paths) with fresh history-derived projects."""
    import time as _time

    cache = app.state._scan_cache
    now = _time.time()
    if roots and now - cache["at"] > 30:
        cache["paths"] = _scan_project_paths(roots)
        cache["at"] = now
    paths: set[str] = set(cache["paths"]) if roots else set()
    for wd in store.distinct_workspaces():
        if wd:
            paths.add(_resolved(wd))
    # run stats per workspace (newest first from list_runs ordering)
    by_ws: dict[str, list[dict[str, Any]]] = {}
    for r in store.list_runs(limit=100000):
        by_ws.setdefault(_resolved(r["workspace_dir"]), []).append(r)
    out: list[dict[str, Any]] = []
    for path in sorted(paths):
        p = Path(path)
        exists = p.is_dir()
        dir_cfg = p / ".devswarm" / "pipeline.toml"
        file_cfg = p / "devswarm.toml"
        if exists and dir_cfg.is_file():
            config_source = f"project:{dir_cfg}"
            has_config = True
        elif exists and file_cfg.is_file():
            config_source = f"project:{file_cfg}"
            has_config = True
        else:
            config_source = "default"
            has_config = False
        runs = by_ws.get(path, [])
        last = runs[0] if runs else None
        wt_supported, wt_default, wt_base = _worktree_flags(p)
        out.append({
            "id": _project_id(path),
            "name": p.name or path,
            "path": path,
            "in_allowlist": bool(roots) and any(path == r or path.startswith(r + "/") for r in roots),
            "missing": not exists,
            "has_config": has_config,
            "config_source": config_source,
            "runs": len(runs),
            "active": any(r["outcome"] == "RUNNING" for r in runs),
            "worktree_supported": wt_supported,
            "worktree_default": wt_default,
            "base_branch": wt_base,
            "last_outcome": last["outcome"] if last else None,
            "last_at": last["created_at"] if last else None,
        })
    with_runs = sorted([p for p in out if p["runs"]], key=lambda p: p["last_at"] or "", reverse=True)
    zero = sorted([p for p in out if not p["runs"]], key=lambda p: (p["name"], p["path"]))
    return with_runs + zero


def _snapshot_hash(rows: list[dict[str, Any]]) -> str:
    import hashlib

    return hashlib.sha1(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


async def _runs_feed(store: RunStore, poll_interval: float = 1.0, heartbeat_every: int = 15,
                     workspace: str | None = None):
    """Yield the runs list immediately, then only when it changes (+ heartbeats)."""
    version = 0
    last_hash = ""
    idle = 0
    while True:
        rows = _runs_snapshot(store, workspace=workspace)
        digest = _snapshot_hash(rows)
        if digest != last_hash:
            last_hash = digest
            version += 1
            yield f"data: {json.dumps({'version': version, 'runs': rows})}\n\n"
            idle = 0
        else:
            idle += 1
            if idle >= heartbeat_every:
                idle = 0
                yield ": ping\n\n"
        await asyncio.sleep(poll_interval)


async def _event_stream(store: RunStore, run_id: str, poll_interval: float = 0.4):
    """Replay stored events, then tail until the run leaves RUNNING."""
    last_id = 0
    while True:
        for ev in store.get_events(run_id, after_id=last_id):
            last_id = ev["id"]
            yield f"id: {ev['id']}\nevent: {ev['kind']}\ndata: {ev['payload']}\n\n"
        row = store.get_run(run_id)
        if row and row["outcome"] != "RUNNING":
            yield "event: done\ndata: {}\n\n"
            return
        await asyncio.sleep(poll_interval)
