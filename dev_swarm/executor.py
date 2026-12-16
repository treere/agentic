"""In-process background executor: submit returns at once, runs in worker threads."""

from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from .api import run_task
from .config import PipelineConfig, resolve_pipeline
from .models import RunConfig
from .observability import event
from .orchestrator import Roles, WorkspaceBusyError
from .store import RunStore
from .workspace import Workspace


class Executor:
    def __init__(self, store: RunStore, pool_size: int = 4, pipeline: PipelineConfig | None = None,
                 pipeline_source: str = "default"):
        self.store = store
        self.pipeline = pipeline
        self.pipeline_source = pipeline_source
        self._pool = ThreadPoolExecutor(max_workers=pool_size, thread_name_prefix="swarm")
        self._tokens: dict[str, threading.Event] = {}
        self._active: dict[str, str] = {}  # resolved workspace root -> run_id
        self._futures: dict[str, Future] = {}
        self._lock = threading.Lock()

    def submit(
        self, task: str, workspace_dir: str, config: RunConfig | None = None,
        roles: Roles | None = None, pipeline: PipelineConfig | None = None,
        request: dict | None = None,
    ) -> str:
        ws = Workspace(workspace_dir)  # raises if missing
        if not ws.is_git_repo():
            raise ValueError(f"not a git repository: {ws.root}")
        key = str(ws.root)
        # Secrets travel with the project: workspace .env (plus explicit file
        # at the CLI layer) is loaded before the run. Real env always wins.
        from .dotenv import snapshot_env

        env_snapshot = snapshot_env(None, key)
        from .memory import build_digest

        memory_digest = build_digest(self.store, key)
        run_id = uuid4().hex[:12]
        token = threading.Event()
        if pipeline is not None:
            pipe, source = pipeline, "explicit:provided"
        elif self.pipeline is not None:
            pipe, source = self.pipeline, self.pipeline_source
        else:
            # Per-submit discovery: explicit flag handled by callers, else
            # workspace devswarm.toml, else built-in default. Broken project
            # files raise ValueError naming the file (mapped to 422 upstream).
            pipe, source = resolve_pipeline(None, key)
        config_eff = config or RunConfig()
        use_wt = bool(config_eff.worktree)
        exec_dir = key
        lock_key = key
        with self._lock:
            if not use_wt and key in self._active:
                raise WorkspaceBusyError(f"workspace busy: {key}")
            if use_wt:
                import tempfile
                from pathlib import Path as _P

                from . import tools_git

                wt_path = _P(tempfile.gettempdir()) / f"devswarm-{run_id}"
                branch = tools_git.task_branch_name(run_id, task)
                try:
                    tools_git.worktree_add(ws, branch, str(wt_path))
                except Exception as exc:
                    raise ValueError(f"cannot create worktree: {exc}") from exc
                exec_dir = str(wt_path)
                lock_key = exec_dir
            self._active[lock_key] = run_id
            self._tokens[run_id] = token
            self.store.create_run(run_id, task, key, pipeline_source=source)
            if request is not None:
                self.store.save_request(run_id, {**request, "pipeline_source": source})
            fut = self._pool.submit(self._run, run_id, task, key, config_eff, roles,
                                        pipe, token, source, env_snapshot, memory_digest,
                                        exec_dir, lock_key)
            self._futures[run_id] = fut
        event(run_id, "submitted", workspace=key)
        return run_id

    def cancel(self, run_id: str) -> bool:
        """Signal cancellation. True if a live run was holding the token."""
        with self._lock:
            token = self._tokens.get(run_id)
        if token is None:
            return False
        token.set()
        return True

    def resubmit(self, run_id: str) -> str:
        """Start a new run with the exact parameters stored for *run_id*."""
        stored = self.store.get_request(run_id)
        if stored is None:
            raise ValueError(f"no stored submit parameters for run {run_id}")
        config = RunConfig(
            max_iterations=stored.get("max_iterations", 3),
            max_tokens=stored.get("max_tokens", 0),
            command_timeout=stored.get("command_timeout", 120.0),
            allow_push=stored.get("allow_push", False),
            open_pr=stored.get("open_pr", False),
            worktree=stored.get("worktree", False),
            model=stored.get("model"),
        )
        return self.submit(stored["task"], stored["workspace_dir"], config, request=stored)

    def _run(self, run_id: str, task: str, workspace_dir: str, config: RunConfig,
               roles: Roles | None, pipeline: PipelineConfig | None,
               cancel: threading.Event, pipeline_source: str = "",
               env_snapshot: dict | None = None, memory_digest: str = "",
               exec_dir: str | None = None, lock_key: str | None = None) -> None:
        from .dotenv import scoped_env

        try:
            with scoped_env(env_snapshot or {}):
                result = run_task(task, exec_dir or workspace_dir, config, roles=roles, run_id=run_id,
                                  pipeline=pipeline, cancel=cancel, pipeline_source=pipeline_source,
                                  memory_digest=memory_digest)
            if (exec_dir or workspace_dir) != workspace_dir:
                result.workspace_dir = workspace_dir  # history groups by the repo, not the worktree
            self.store.save_result(result)
        except Exception as exc:  # never let the thread die silently
            self.store.append_event(run_id, "failed", {"error": str(exc)[:300]})
            self.store.update_run(run_id, {"outcome": "FAILED", "phase": "failed", "error": str(exc)[:500]})
        finally:
            eff = exec_dir or workspace_dir
            if eff != workspace_dir:
                try:
                    from . import tools_git
                    from .workspace import Workspace as _Ws

                    tools_git.worktree_remove(_Ws(workspace_dir), eff)
                except Exception as exc:
                    try:
                        self.store.append_event(run_id, "worktree_cleanup_failed",
                                                {"path": eff, "error": str(exc)[:200]})
                    except Exception:
                        pass
            with self._lock:
                self._active.pop(lock_key or workspace_dir, None)
                self._futures.pop(run_id, None)
                self._tokens.pop(run_id, None)

    def is_active(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._futures

    def active_for(self, workspace_dir: str) -> str | None:
        try:
            key = str(Path(workspace_dir).expanduser().resolve())
        except Exception:
            return None
        with self._lock:
            return self._active.get(key)

    def shutdown(self) -> None:
        """Mark in-flight runs interrupted; stop accepting new work."""
        with self._lock:
            pending = dict(self._active)
        for ws_key, run_id in pending.items():
            self.store.append_event(run_id, "interrupted", {"workspace": ws_key})
            self.store.update_run(run_id, {"outcome": "INTERRUPTED", "phase": "failed",
                                           "error": "service shutdown before completion"})
        self._pool.shutdown(wait=False, cancel_futures=True)
