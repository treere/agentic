"""HTTP service: async submit, run queries, live SSE event stream."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import observability
from .config import PipelineConfig, load_pipeline, resolve_pipeline
from .executor import Executor
from .models import RunConfig
from .orchestrator import WorkspaceBusyError
from .store import RunStore
from .workspace import Workspace

UI_DIR = Path(__file__).parent / "ui"


class SubmitRequest(BaseModel):
    task: str = Field(min_length=1)
    workspace_dir: str = Field(min_length=1)
    max_iterations: int = Field(default=3, ge=0, le=1000)
    max_tokens: int = Field(default=0, ge=0)
    tool_calls_limit: int = Field(default=100, ge=0, le=100000)
    request_limit: int | None = Field(default=None, ge=1, le=100000)
    command_timeout: float = Field(default=120.0, gt=0, le=86400.0)
    allow_push: bool = False
    open_pr: bool = False
    worktree: bool = False
    skip_approvals: bool = False
    task_kind: str = Field(default="auto", pattern="^(auto|bugfix|feature|refactor|docs|chore)$")
    pipeline_name: str = Field(default="", pattern=r"^([A-Za-z0-9_-]*)$")
    stall_gate_after: int = Field(default=0, ge=0, le=10)
    base_branch: str = ""
    model: str | None = None


class QueueResumeRequest(BaseModel):
    workspace: str = ""


class ApproveRequest(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")


class QueueUpdateRequest(BaseModel):
    task: str | None = None
    max_iterations: int | None = Field(default=None, ge=0, le=1000)
    max_tokens: int | None = Field(default=None, ge=0)
    tool_calls_limit: int | None = Field(default=None, ge=0, le=100000)
    request_limit: int | None = Field(default=None, ge=1, le=100000)
    command_timeout: float | None = Field(default=None, gt=0, le=86400.0)
    allow_push: bool | None = None
    open_pr: bool | None = None
    skip_approvals: bool | None = None
    task_kind: str | None = Field(default=None, pattern="^(auto|bugfix|feature|refactor|docs|chore)$")
    pipeline_name: str | None = Field(default=None, pattern=r"^([A-Za-z0-9_-]*)$")
    model: str | None = None
    stall_gate_after: int | None = Field(default=None, ge=0, le=10)


from .projects import collect_branch_diff as _collect_branch_diff
from .projects import present_run as _present_run
from .projects import present_summary as _present_summary
from .projects import project_id as _project_id
from .projects import resolved as _resolved
from .projects import scan_project_paths as _scan_project_paths
from .projects import summarize_projects as _summarize_projects
from .projects import validate_workspace as _validate_workspace


def create_app(store_path: str | Path = ".dev_swarm.db", pool_size: int = 4,
               config_path: str | None = None,
               allowed_roots: list[str] | None = None,
               auth_token: str | None = None) -> FastAPI:
    store = RunStore(store_path)
    observability.attach_event_store(store)
    # Close runs a previous (now dead) process left RUNNING; rows owned by a
    # live pid are untouched.
    store.interrupt_stale_runs(os.getpid(), datetime.now(timezone.utc).isoformat())
    token = auth_token if auth_token is not None else (os.environ.get("DEV_SWARM_TOKEN") or "")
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

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        executor.shutdown()

    app = FastAPI(title="dev-swarm", version="0.1.0", lifespan=lifespan)
    app.state.executor = executor
    app.state.store = store

    if token:
        @app.middleware("http")
        async def _require_token(request: Request, call_next):
            path = request.url.path
            if path.startswith("/runs") or path.startswith("/projects") or path == "/queue" or path.startswith("/queue/"):
                supplied = (request.headers.get("x-devswarm-token")
                            or request.query_params.get("token") or "")
                if not hmac.compare_digest(supplied, token):
                    return JSONResponse({"detail": "unauthorized"}, status_code=401)
            return await call_next(request)
    # scan cache: paths only (summaries/counts stay fresh); history merged per request
    app.state._scan_cache: dict[str, Any] = {"at": 0.0, "paths": set()}

    def _check_workspace(raw: str) -> Workspace:
        try:
            return _validate_workspace(raw, roots)
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/runs", status_code=202)
    def submit_run(req: SubmitRequest) -> dict[str, str]:
        ws = _check_workspace(req.workspace_dir)
        config = RunConfig(
            max_iterations=req.max_iterations, max_tokens=req.max_tokens,
            tool_calls_limit=req.tool_calls_limit, request_limit=req.request_limit,
            command_timeout=req.command_timeout,
            allow_push=req.allow_push, open_pr=req.open_pr, worktree=req.worktree,
            skip_approvals=req.skip_approvals,
            task_kind=req.task_kind,
            pipeline_name=req.pipeline_name,
            stall_gate_after=req.stall_gate_after,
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
        summaries = [_present_summary(r) for r in rows]
        positions = {e["run_id"]: e["position_in_workspace"] for e in executor.queue_snapshot()}
        for s in summaries:
            s["queue_position"] = positions.get(s["run_id"])
        return summaries

    @app.get("/runs/events")
    async def stream_runs(workspace: str | None = None) -> StreamingResponse:
        """Single multiplexed stream for the runs list: one quiet connection.

        Emits the full list immediately, then re-emits only when it changes
        (plus heartbeats). Replaces client-side polling of GET /runs.
        Optional `workspace` scopes the stream to one project.
        """
        return StreamingResponse(_runs_feed(store, workspace=_resolved(workspace) if workspace else None, executor=executor),
                                 media_type="text/event-stream")

    @app.get("/projects")
    def list_projects() -> list[dict[str, Any]]:
        return _projects_summary(app, store, roots)

    def _find_project(project_id: str) -> dict[str, Any]:
        for proj in _projects_summary(app, store, roots):
            if proj["id"] == project_id:
                return proj
        raise HTTPException(404, f"unknown project id: {project_id}")

    @app.get("/projects/{project_id}/memory")
    def project_memory(project_id: str) -> dict[str, Any]:
        proj = _find_project(project_id)
        return {"project_id": project_id,
                "entries": store.list_memory(proj["path"], limit=200)}

    @app.delete("/projects/{project_id}/memory/{entry_id}")
    def delete_memory(project_id: str, entry_id: int) -> dict[str, Any]:
        proj = _find_project(project_id)
        if not store.delete_memory(entry_id, proj["path"]):
            raise HTTPException(404, f"unknown memory entry: {entry_id}")
        return {"deleted": entry_id}

    def _redact_obj(value: Any) -> Any:
        if isinstance(value, str):
            return observability.redact(value)
        if isinstance(value, list):
            return [_redact_obj(v) for v in value]
        if isinstance(value, dict):
            return {k: _redact_obj(v) for k, v in value.items()}
        return value

    @app.get("/projects/{project_id}/config")
    def project_config(project_id: str, pipeline_name: str = "") -> dict[str, Any]:
        from .projects import project_component_files

        proj = _find_project(project_id)
        if pipeline_name:
            try:
                cfg, source = resolve_pipeline(None, proj["path"], pipeline_name=pipeline_name)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
        elif pipeline is not None:
            cfg, source = pipeline, source
        else:
            try:
                cfg, source = resolve_pipeline(None, proj["path"])
            except ValueError as exc:
                raise HTTPException(422, str(exc))
        return {"project_id": project_id, "source": source,
                "config": _redact_obj(cfg.model_dump(exclude={"warnings"})),
                "warnings": _redact_obj(list(cfg.warnings)),
                "files": project_component_files(proj["path"])}

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        row["active"] = executor.is_active(run_id)
        row["awaiting_approval"] = executor.pending_approval(run_id)
        row["queue_position"] = executor.queue_position(run_id)
        _req = store.get_request(run_id) or {}
        row["pipeline_name"] = _req.get("pipeline_name", "")
        row["max_iterations"] = _req.get("max_iterations", row.get("iterations"))
        row["allow_push"] = bool(_req.get("allow_push"))
        row["open_pr"] = bool(_req.get("open_pr"))
        row["worktree"] = bool(_req.get("worktree"))
        row["project_id"] = _project_id(row["workspace_dir"]) if row.get("workspace_dir") else None
        row["task_kind"] = _req.get("task_kind", "auto")
        row["model"] = _req.get("model")
        row["skip_approvals"] = bool(_req.get("skip_approvals"))
        # Kind/risk fallbacks for pipelines without planner/reviewer: the
        # classified / risk_assessed events are the source of truth there.
        _cls = _risk = None
        for _e in store.all_events(run_id):
            if _e["kind"] == "classified":
                _cls = _e
            elif _e["kind"] == "risk_assessed":
                _risk = _e

        def _payload(ev):
            if ev is None:
                return {}
            try:
                parsed = json.loads(ev["payload"] or "{}")
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}

        row["classified_kind"] = _payload(_cls).get("task_kind")
        _rp = _payload(_risk)
        row["assessed_risk"] = _rp.get("risk")
        row["assessed_risk_reason"] = _rp.get("reason", "")
        return _present_run(row)

    @app.post("/runs/{run_id}/approve")
    def approve_run(run_id: str, req: ApproveRequest) -> dict[str, Any]:
        if store.get_run(run_id) is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        if not executor.approve(run_id, req.decision == "approve"):
            raise HTTPException(409, f"run {run_id} is not waiting at an approval gate")
        return {"run_id": run_id, "decision": req.decision}

    @app.get("/runs/{run_id}/events")
    async def stream_events(run_id: str) -> StreamingResponse:
        if store.get_run(run_id) is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        return StreamingResponse(_event_stream(store, run_id), media_type="text/event-stream")

    @app.get("/queue")
    def queue_list() -> dict[str, Any]:
        return {"queue": executor.queue_snapshot()}

    @app.post("/queue/resume")
    def queue_resume(req: QueueResumeRequest) -> dict[str, Any]:
        resumed = executor.resume_queue(req.workspace or None)
        return {"resumed": resumed, "paused_workspaces": executor.paused_workspaces()}

    @app.patch("/runs/{run_id}")
    def update_run(run_id: str, req: QueueUpdateRequest) -> dict[str, Any]:
        if store.get_run(run_id) is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        changes = {k: v for k, v in req.model_dump(exclude_none=True).items()}
        try:
            updated = executor.update_queued(run_id, **changes)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if not updated:
            raise HTTPException(409, f"run {run_id} is not queued")
        return {"run_id": run_id, "queued": True}

    @app.post("/runs/{run_id}/promote")
    def promote_run(run_id: str) -> dict[str, Any]:
        if store.get_run(run_id) is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        if not executor.promote_queued(run_id):
            raise HTTPException(409, f"run {run_id} is not queued")
        return {"run_id": run_id, "promoted": True}

    @app.delete("/runs/{run_id}", status_code=202)
    def cancel_run(run_id: str) -> dict[str, Any]:
        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        if row["outcome"] not in ("RUNNING", "QUEUED"):
            raise HTTPException(409, f"run {run_id} already terminal ({row['outcome']})")
        status = executor.cancel(run_id)
        if status:
            return {"run_id": run_id, "status": status}
        # Stale RUNNING row with no live worker (e.g. after a restart): close it.
        executor.close_stale(run_id)
        return {"run_id": run_id, "status": "cancelled"}

    @app.get("/runs/{run_id}/diff")
    def run_diff(run_id: str) -> dict[str, Any]:
        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        try:
            return _collect_branch_diff(row)
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": app.version,
                "active_runs": executor.active_count()}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(UI_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/styles.css")
    def styles() -> FileResponse:
        return FileResponse(UI_DIR / "styles.css", media_type="text/css", headers={"Cache-Control": "no-cache"})

    @app.get("/app.js")
    def app_js() -> FileResponse:
        return FileResponse(UI_DIR / "app.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})

    return app


def _runs_snapshot(store: RunStore, workspace: str | None = None) -> list[dict[str, Any]]:
    if workspace:
        rows = store.list_runs_filtered(workspace_exact=workspace, limit=100000, light=True)
    else:
        rows = store.list_runs_filtered(limit=100, light=True)
    return [_present_summary(r) for r in rows]


def _snapshot_hash(rows: list[dict[str, Any]]) -> str:
    import hashlib

    return hashlib.sha1(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def _projects_summary(app: FastAPI, store: RunStore, roots: list[str]) -> list[dict[str, Any]]:
    """Merge scan discoveries (cached paths) with fresh history-derived projects."""
    import time as _time

    cache = app.state._scan_cache
    now = _time.time()
    if roots and now - cache["at"] > 30:
        cache["paths"] = _scan_project_paths(roots)
        cache["at"] = now
    scan_paths = set(cache["paths"]) if roots else set()
    return _summarize_projects(store, roots, scan_paths=scan_paths)


_SNAP_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def _runs_snapshot_cached(store: RunStore, workspace: str | None = None, ttl: float = 1.0) -> list[dict[str, Any]]:
    """Shared snapshot: every SSE tab reuses one DB scan per TTL window."""
    import time as _time

    key = (str(store.path), workspace or "")
    now = _time.monotonic()
    hit = _SNAP_CACHE.get(key)
    if hit is not None and now - hit[0] < ttl:
        return hit[1]
    rows = _runs_snapshot(store, workspace=workspace)
    if len(_SNAP_CACHE) > 64:
        _SNAP_CACHE.clear()  # bound growth: entries rebuild within one TTL
    _SNAP_CACHE[key] = (now, rows)
    return rows


async def _runs_feed(store: RunStore, poll_interval: float = 1.0, heartbeat_every: int = 15,
                     workspace: str | None = None, executor=None):
    """Yield the runs list immediately, then only when it changes (+ heartbeats)."""
    version = 0
    last_hash = ""
    idle = 0
    while True:
        rows = _runs_snapshot_cached(store, workspace=workspace, ttl=poll_interval)
        if executor is not None:
            positions = {e["run_id"]: e["position_in_workspace"] for e in executor.queue_snapshot()}
            rows = [{**r, "queue_position": positions.get(r["run_id"])} for r in rows]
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
    """Replay stored events, then tail until the run leaves RUNNING.

    Wire format: unnamed SSE events whose JSON payload carries "kind"
    (injected last, so payload keys cannot spoof it), terminated by a
    {"kind": "done"} data payload. Consumers need no kind registry.
    """
    last_id = 0
    while True:
        for ev in store.get_events(run_id, after_id=last_id):
            last_id = ev["id"]
            try:
                payload = json.loads(ev["payload"] or "{}")
            except Exception:
                payload = {"raw": ev["payload"]}
            if not isinstance(payload, dict):
                payload = {"value": payload}
            payload["kind"] = ev["kind"]
            yield f"id: {ev['id']}\ndata: {json.dumps(payload)}\n\n"
        row = store.get_run(run_id)
        if row and row["outcome"] not in ("RUNNING", "QUEUED"):
            yield 'data: {"kind": "done"}\n\n'
            return
        await asyncio.sleep(poll_interval)
