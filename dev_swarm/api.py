"""Programmatic entry: run_task(task, workspace_dir, config) -> RunResult."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from uuid import uuid4

from .models import RunConfig, RunResult
from .observability import event
from .orchestrator import Roles, run_orchestration
from .config import PipelineConfig, resolve_pipeline


def run_task(
    task: str, workspace_dir: str, config: RunConfig | None = None,
    roles: Roles | None = None, run_id: str | None = None,
    pipeline: PipelineConfig | None = None, cancel: threading.Event | None = None,
    pipeline_source: str = "", memory_digest: str = "",
    approval_waiter=None, store=None, pipeline_name: str = "",
) -> RunResult:
    config = config or RunConfig()
    if pipeline is None and pipeline_name:
        pipeline, resolved = resolve_pipeline(None, workspace_dir, pipeline_name=pipeline_name)
        pipeline_source = pipeline_source or resolved
    if pipeline is None:
        pipeline, resolved = resolve_pipeline(None, workspace_dir)
        pipeline_source = pipeline_source or resolved
    result = run_orchestration(task, workspace_dir, config, run_id=run_id or uuid4().hex[:12],
                               roles=roles, pipeline=pipeline, cancel=cancel,
                               pipeline_source=pipeline_source or "explicit:provided", memory_digest=memory_digest,
                               approval_waiter=approval_waiter, store=store)
    event(result.run_id, "result", outcome=result.outcome)
    _persist(result, config.store_dir)
    return result


def _persist(result: RunResult, store_dir: str) -> Path | None:
    if not store_dir:
        return None  # opt-in: service/library runs live in the SQLite store
    try:
        dest = Path(store_dir)
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / f"{result.run_id}.json"
        path.write_text(json.dumps(result.model_dump(), indent=2))
        return path
    except Exception as exc:
        from .observability import log

        log.warning("run %s: could not persist JSON record: %s", result.run_id, exc)
        return None


def load_run(run_id: str, store_dir: str = ".dev_swarm_runs") -> RunResult:
    path = Path(store_dir) / f"{run_id}.json"
    return RunResult.model_validate_json(path.read_text())
