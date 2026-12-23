"""In-process background executor: submit returns at once, runs in worker threads."""

from __future__ import annotations

import os
import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from .api import run_task
from .config import PipelineConfig, effective_base_branch, effective_worktree, resolve_pipeline
from .models import RunConfig
from .observability import add_secret, event
from .orchestrator import Roles, WorkspaceBusyError
from .store import RunStore
from .workspace import Workspace

_SECRET_KEY_RE = re.compile(r"(key|token|secret|password|passwd)", re.I)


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
        self._approvals: dict[str, dict] = {}  # run_id -> pending gate {step, event, decision}
        self._lock = threading.Lock()
        try:
            self._daily_token_budget = int(os.environ.get("DEV_SWARM_DAILY_TOKEN_BUDGET") or 0)
        except ValueError:
            self._daily_token_budget = 0

    def submit(
        self, task: str, workspace_dir: str, config: RunConfig | None = None,
        roles: Roles | None = None, pipeline: PipelineConfig | None = None,
        request: dict | None = None,
    ) -> str:
        ws = Workspace(workspace_dir)  # raises if missing
        if not ws.is_git_repo():
            raise ValueError(f"not a git repository: {ws.root}")
        key = str(ws.root)
        if self._daily_token_budget > 0:
            used = self.store.tokens_today(key)
            if used >= self._daily_token_budget:
                raise ValueError(
                    f"daily token budget exceeded for {key} ({used}/{self._daily_token_budget} tokens today)")
        # Secrets travel with the project: workspace .env (plus explicit file
        # at the CLI layer) is loaded before the run. Real env always wins.
        from .dotenv import snapshot_env

        env_snapshot = snapshot_env(None, key)
        # Exact-value redaction for this workspace's secrets: pattern-based
        # redaction alone misses values printed without a `key=` label.
        for secret_value in env_snapshot.values():
            add_secret(secret_value)
        # The snapshot excludes keys present in the real environment — the
        # common deploy style (exported API key) — so register those too.
        for env_name, env_value in os.environ.items():
            if _SECRET_KEY_RE.search(env_name):
                add_secret(env_value)
        from .memory import build_digest

        memory_digest = build_digest(self.store, key, task=task)
        run_id = uuid4().hex[:12]
        token = threading.Event()
        config_eff_pre = config or RunConfig()
        if pipeline is not None:
            pipe, source = pipeline, "explicit:provided"
        elif self.pipeline is not None:
            pipe, source = self.pipeline, self.pipeline_source
        elif config_eff_pre.pipeline_name:
            pipe, source = resolve_pipeline(None, key, pipeline_name=config_eff_pre.pipeline_name)
        else:
            # Per-submit discovery: explicit flag handled by callers, else
            # workspace devswarm.toml, else built-in default. Broken project
            # files raise ValueError naming the file (mapped to 422 upstream).
            pipe, source = resolve_pipeline(None, key)
        config_eff = config or RunConfig()
        eff_wt = effective_worktree(bool(config_eff.worktree), pipe)  # ValueError -> 422 upstream
        eff_base = effective_base_branch(str(config_eff.base_branch or ""), pipe)
        if eff_base:
            from . import tools_git

            if not tools_git.branch_exists(ws, eff_base):
                raise ValueError(f"base branch not found: {eff_base}")
        lock_key = f"{key}#wt:{run_id}" if eff_wt else key
        with self._lock:
            if lock_key in self._active:
                raise WorkspaceBusyError(f"workspace busy: {key}")
            self._active[lock_key] = run_id
            self._tokens[run_id] = token
            self.store.create_run(run_id, task, key, pipeline_source=source, owner_pid=os.getpid())
            if request is not None:
                self.store.save_request(run_id, {**request, "pipeline_source": source})
            waiter = lambda rid, step: self._wait_approval(rid, step, bool(config_eff.skip_approvals))
            try:
                recalled = self.store.search_memory(key, task, limit=5)
            except Exception:
                recalled = []
            if recalled:
                event(run_id, "memory_recalled", count=len(recalled),
                      entry_ids=[e["id"] for e in recalled])
            fut = self._pool.submit(self._run, run_id, task, key, config_eff, roles,
                                        pipe, token, source, env_snapshot, memory_digest,
                                        lock_key, waiter)
            self._futures[run_id] = fut
        event(run_id, "submitted", workspace=key)
        return run_id

    def close_stale(self, run_id: str) -> None:
        """Close a RUNNING row with no live worker (e.g. after a restart)."""
        self.store.append_event(run_id, "cancelled", {"note": "no live worker; marked stale"})
        self.store.update_run(run_id, {"outcome": "CANCELLED", "phase": "cancelled",
                                       "error": "cancelled while not active (stale run)"})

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
            skip_approvals=stored.get("skip_approvals", False),
            task_kind=stored.get("task_kind", "auto"),
            pipeline_name=stored.get("pipeline_name", ""),
            stall_gate_after=stored.get("stall_gate_after", 0),
            base_branch=stored.get("base_branch", ""),
            model=stored.get("model"),
        )
        return self.submit(stored["task"], stored["workspace_dir"], config, request=stored)

    def _wait_approval(self, run_id: str, step, skip: bool = False) -> str:
        """Block until a human decides at a gate (or cancel/timeout).

        Returns "approve" | "reject" | "timeout" | "auto_approve".
        """
        if skip:
            return "auto_approve"
        import time as _time

        entry: dict = {"step": step.name, "event": threading.Event(), "decision": None}
        with self._lock:
            self._approvals[run_id] = entry
        try:
            self.store.update_run(run_id, {"phase": "approval"})
            token = self._tokens.get(run_id)
            deadline = (_time.monotonic() + step.gate_timeout) if step.gate_timeout > 0 else None
            while True:
                if entry["event"].wait(timeout=0.25):
                    return entry["decision"] or "reject"
                if token is not None and token.is_set():
                    return "reject"  # orchestrator converts via its cancel check
                if deadline is not None and _time.monotonic() >= deadline:
                    return "timeout"
        finally:
            with self._lock:
                self._approvals.pop(run_id, None)

    def approve(self, run_id: str, approved: bool) -> bool:
        """Resolve a pending gate. False when the run is not waiting."""
        with self._lock:
            entry = self._approvals.get(run_id)
            if entry is None or entry.get("decision") is not None:
                return False
            entry["decision"] = "approve" if approved else "reject"
        entry["event"].set()
        return True

    def pending_approval(self, run_id: str) -> str | None:
        """Gated step name while the run waits for a decision, else None."""
        with self._lock:
            entry = self._approvals.get(run_id)
            return entry["step"] if entry and entry.get("decision") is None else None

    def _run(self, run_id: str, task: str, workspace_dir: str, config: RunConfig,
               roles: Roles | None, pipeline: PipelineConfig | None,
               cancel: threading.Event, pipeline_source: str = "",
               env_snapshot: dict | None = None, memory_digest: str = "",
               lock_key: str | None = None, approval_waiter=None) -> None:
        from .dotenv import scoped_env

        try:
            with scoped_env(env_snapshot or {}):
                result = run_task(task, workspace_dir, config, roles=roles, run_id=run_id,
                                  pipeline=pipeline, cancel=cancel, pipeline_source=pipeline_source,
                                  memory_digest=memory_digest, approval_waiter=approval_waiter, store=self.store)
            self.store.save_result(result)
        except Exception as exc:  # never let the thread die silently
            self.store.append_event(run_id, "failed", {"error": str(exc)[:300]})
            self.store.update_run(run_id, {"outcome": "FAILED", "phase": "failed", "error": str(exc)[:500]})
        finally:
            with self._lock:
                self._active.pop(lock_key or workspace_dir, None)
                self._futures.pop(run_id, None)
                self._tokens.pop(run_id, None)
                self._approvals.pop(run_id, None)

    def active_count(self) -> int:
        with self._lock:
            return len(self._futures)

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
            waiting = list(self._approvals.values())
        for entry in waiting:  # release gate waiters so worker threads can exit
            if entry.get("decision") is None:
                entry["decision"] = "reject"
            entry["event"].set()
        for ws_key, run_id in pending.items():
            self.store.append_event(run_id, "interrupted", {"workspace": ws_key})
            self.store.update_run(run_id, {"outcome": "INTERRUPTED", "phase": "failed",
                                           "error": "service shutdown before completion"})
        self._pool.shutdown(wait=False, cancel_futures=True)
