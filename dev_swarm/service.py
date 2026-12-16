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
    command_timeout: float = 120.0
    allow_push: bool = False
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
        "outcome": row["outcome"], "phase": row["phase"], "iterations": row["iterations"],
        "error": row["error"], "created_at": row["created_at"], "finished_at": row["finished_at"],
    }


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
            max_iterations=req.max_iterations, command_timeout=req.command_timeout,
            allow_push=req.allow_push, model=req.model,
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
    def list_runs() -> list[dict[str, Any]]:
        return [_present_summary(r) for r in store.list_runs()]

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        row = store.get_run(run_id)
        if row is None:
            raise HTTPException(404, f"unknown run id: {run_id}")
        row["active"] = executor.is_active(run_id)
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
