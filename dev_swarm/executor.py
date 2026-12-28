"""In-process background executor: submit returns at once, runs in worker threads."""

from __future__ import annotations

import os
import re
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .api import run_task
from .config import PipelineConfig, effective_base_branch, effective_worktree, resolve_pipeline
from .models import RunConfig
from .observability import add_secret, event, log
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
        self._tokens: dict[str, threading.Event] = {}
        self._approvals: dict[str, dict] = {}  # run_id -> pending gate {step, event, decision}
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        # Scheduler state: FIFO pending queue; a lock key runs one at a time.
        self._pending: deque[str] = deque()
        self._pending_params: dict[str, dict] = {}
        self._running_keys: dict[str, str] = {}  # lock_key -> run_id (executing only)
        self._running_ids: set[str] = set()
        # Workspace keys paused after a FAILED run; persisted in the store
        # so pauses survive restarts (loaded here, before any scheduling).
        self._paused_keys: set[str] = set(store.list_paused_workspaces())
        self._stopping = False
        try:
            self._daily_token_budget = int(os.environ.get("DEV_SWARM_DAILY_TOKEN_BUDGET") or 0)
        except ValueError:
            self._daily_token_budget = 0
        self._workers = [
            threading.Thread(target=self._worker, daemon=True, name=f"swarm-{i}")
            for i in range(max(1, pool_size))]
        for w in self._workers:
            w.start()
        self._warn_other_owners()
        self._resume_queued()


    def _prepare_env_snapshot(self, key: str) -> dict:
        """Snapshot workspace .env values and register secrets for redaction."""
        from .dotenv import snapshot_env

        snapshot = snapshot_env(None, key)
        # Exact-value redaction for this workspace's secrets: pattern-based
        # redaction alone misses values printed without a `key=` label.
        for secret_value in snapshot.values():
            add_secret(secret_value)
        # The snapshot excludes keys present in the real environment — the
        # common deploy style (exported API key) — so register those too.
        for env_name, env_value in os.environ.items():
            if _SECRET_KEY_RE.search(env_name):
                add_secret(env_value)
        return snapshot

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    def _warn_other_owners(self) -> None:
        """Warn when another live process owns runs in this database.

        Queue, workspace locks and approval gates are per-process, so two
        control processes (serve + dev-swarm-mcp) on one DB split control.
        Best-effort: a warning must never block startup.
        """
        try:
            rows = self.store.list_runs_filtered(outcome="RUNNING", limit=1000, light=True)
            others = sorted({int(r["owner_pid"]) for r in rows
                             if r.get("owner_pid") and int(r["owner_pid"]) != os.getpid()
                             and self._pid_alive(int(r["owner_pid"]))})
            if others:
                log.warning(
                    "another dev-swarm process (pid %s) owns runs in this database; "
                    "queue, locks and approvals are per-process - run one control "
                    "process per DB", ", ".join(str(p_) for p_ in others))
        except Exception:
            pass

    def _resume_queued(self) -> None:
        """Re-enqueue QUEUED rows left by a dead previous process (startup).

        Params are rebuilt from the stored submit request (pipeline
        re-resolved, env snapshot and memory digest rebuilt). Rows owned
        by a still-live pid are skipped; corrupt rows are interrupted.
        """
        try:
            rows = self.store.list_runs_filtered(outcome="QUEUED", limit=100000)
        except Exception:
            return
        for row in reversed(rows):  # created_at desc -> FIFO asc
            run_id = row["run_id"]
            owner_pid = int(row.get("owner_pid") or 0)
            if owner_pid and owner_pid != os.getpid() and self._pid_alive(owner_pid):
                continue  # owned by a live process sharing this store
            req = self.store.get_request(run_id)
            if not req or not req.get("task") or not req.get("workspace_dir"):
                self.store.append_event(run_id, "interrupted",
                                        {"note": "queued run lost its submit parameters (restart)"})
                self.store.update_run(run_id, {
                    "outcome": "INTERRUPTED", "phase": "failed",
                    "error": "queued run lost its submit parameters (restart)"})
                continue
            try:
                ws = Workspace(req["workspace_dir"])
                key = str(ws.root)
                config = RunConfig(
                    max_iterations=req.get("max_iterations", 3),
                    max_tokens=req.get("max_tokens", 0),
                    tool_calls_limit=req.get("tool_calls_limit", 100),
                    request_limit=req.get("request_limit"),
                    command_timeout=req.get("command_timeout", 120.0),
                    allow_push=req.get("allow_push", False),
                    open_pr=req.get("open_pr", False),
                    worktree=req.get("worktree", False),
                    skip_approvals=req.get("skip_approvals", False),
                    task_kind=req.get("task_kind", "auto"),
                    pipeline_name=req.get("pipeline_name", ""),
                    stall_gate_after=req.get("stall_gate_after", 0),
                    base_branch=req.get("base_branch", ""),
                    model=req.get("model"),
                )
                if self.pipeline is not None:
                    pipe, source = self.pipeline, self.pipeline_source
                elif config.pipeline_name:
                    pipe, source = resolve_pipeline(None, key, pipeline_name=config.pipeline_name)
                else:
                    pipe, source = resolve_pipeline(None, key)
                eff_wt = effective_worktree(bool(config.worktree), pipe)
                eff_base = effective_base_branch(str(config.base_branch or ""), pipe)
                if eff_base:
                    from . import tools_git

                    if not tools_git.branch_exists(ws, eff_base):
                        raise ValueError(f"base branch not found: {eff_base}")
                from .memory import build_digest

                env_snapshot = self._prepare_env_snapshot(key)
                memory_digest = build_digest(self.store, key, task=req["task"])
                token = threading.Event()
                waiter = lambda rid, step: self._wait_approval(  # noqa: E731
                    rid, step, bool(config.skip_approvals))
                params = {
                    "run_id": run_id, "task": req["task"], "workspace": key,
                    "config": config, "roles": None, "pipeline": pipe,
                    "cancel": token, "pipeline_source": source,
                    "env_snapshot": env_snapshot, "memory_digest": memory_digest,
                    "lock_key": f"{key}#wt:{run_id}" if eff_wt else key,
                    "approval_waiter": waiter,
                    "enqueued_at": row.get("created_at") or "",
                }
            except Exception as exc:
                self.store.append_event(run_id, "interrupted",
                                        {"note": f"restart resume failed: {exc}"})
                self.store.update_run(run_id, {
                    "outcome": "INTERRUPTED", "phase": "failed",
                    "error": f"queued run could not be resumed (restart): {exc}"})
                continue
            with self._cond:
                if run_id in self._pending_params:
                    continue
                self._tokens[run_id] = token
                self._pending_params[run_id] = params
                self._pending.append(run_id)
                self._cond.notify_all()
            self.store.update_run(run_id, {"pipeline_source": source})
            event(run_id, "queued_resumed", workspace=key)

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
        env_snapshot = self._prepare_env_snapshot(key)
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
        if self._stopping:
            raise ValueError("executor is shutting down")
        waiter = lambda rid, step: self._wait_approval(rid, step, bool(config_eff.skip_approvals))
        params = {
            "run_id": run_id, "task": task, "workspace": key, "config": config_eff,
            "roles": roles, "pipeline": pipe, "cancel": token,
            "pipeline_source": source, "env_snapshot": env_snapshot,
            "memory_digest": memory_digest, "lock_key": lock_key,
            "approval_waiter": waiter,
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._cond:
            self._tokens[run_id] = token
            self.store.create_run(run_id, task, key, pipeline_source=source,
                                  owner_pid=os.getpid(), outcome="QUEUED")
            if request is not None:
                self.store.save_request(run_id, {**request, "pipeline_source": source})
            try:
                recalled = self.store.search_memory(key, task, limit=5)
            except Exception:
                recalled = []
            if recalled:
                event(run_id, "memory_recalled", count=len(recalled),
                      entry_ids=[e["id"] for e in recalled])
            self._pending_params[run_id] = params
            self._pending.append(run_id)
            self._cond.notify_all()
        event(run_id, "submitted", workspace=key)
        return run_id

    def close_stale(self, run_id: str) -> None:
        """Close a RUNNING row with no live worker (e.g. after a restart)."""
        self.store.append_event(run_id, "cancelled", {"note": "no live worker; marked stale"})
        self.store.update_run(run_id, {"outcome": "CANCELLED", "phase": "cancelled",
                                       "error": "cancelled while not active (stale run)"})

    def cancel(self, run_id: str) -> str | None:
        """Cancel a run: 'cancelled' if it was queued (removed), 'cancelling'
        if it is executing (token set), None if neither."""
        with self._cond:
            if run_id in self._pending_params:
                self._pending_params.pop(run_id, None)
                try:
                    self._pending.remove(run_id)
                except ValueError:
                    pass
                self._tokens.pop(run_id, None)
                self._approvals.pop(run_id, None)
                self._cond.notify_all()
                queued = True
            else:
                queued = False
                token = self._tokens.get(run_id)
        if queued:
            self.store.append_event(run_id, "cancelled", {"note": "cancelled while queued"})
            self.store.update_run(run_id, {
                "outcome": "CANCELLED", "phase": "cancelled",
                "error": "cancelled while queued",
                "finished_at": datetime.now(timezone.utc).isoformat()})
            return "cancelled"
        if token is None:
            return None
        token.set()
        return "cancelling"

    # -- queue introspection / editing --------------------------------------
    def queue_snapshot(self) -> list[dict]:
        """Pending entries in global FIFO order with per-workspace positions."""
        with self._lock:
            out: list[dict] = []
            per_key: dict[str, int] = {}
            for idx, rid in enumerate(list(self._pending)):
                params = self._pending_params.get(rid)
                if params is None:
                    continue
                lock_key = params["lock_key"]
                per_key[lock_key] = per_key.get(lock_key, 0) + 1
                out.append({
                    "run_id": rid, "workspace": params["workspace"],
                    "task": str(params["task"])[:120],
                    "position_global": idx + 1,
                    "position_in_workspace": per_key[lock_key],
                    "worktree": lock_key != params["workspace"],
                    "pipeline_name": getattr(params["config"], "pipeline_name", ""),
                    "enqueued_at": params["enqueued_at"],
                    "paused": params["workspace"] in self._paused_keys,
                })
            return out

    def queue_position(self, run_id: str) -> int | None:
        for entry in self.queue_snapshot():
            if entry["run_id"] == run_id:
                return entry["position_in_workspace"]
        return None

    def update_queued(self, run_id: str, **changes) -> bool:
        """Edit a QUEUED run's mutable submit parameters before it starts.

        Allowed: task, max_iterations, max_tokens, command_timeout,
        allow_push, open_pr, skip_approvals, task_kind, pipeline_name,
        model, stall_gate_after. Workspace is immutable. Returns False
        when the run is not pending. Raises ValueError on invalid values.
        """
        allowed = {"task", "max_iterations", "max_tokens", "tool_calls_limit", "request_limit", "command_timeout",
                   "allow_push", "open_pr", "skip_approvals", "task_kind",
                   "pipeline_name", "model", "stall_gate_after"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"fields are not editable on a queued run: {sorted(unknown)}")
        with self._lock:
            params = self._pending_params.get(run_id)
            if params is None:
                return False
            current = params["config"]
        merged = current.model_dump()
        for key in allowed - {"task"}:
            if key in changes:
                merged[key] = changes[key]
        new_config = RunConfig(**merged)  # validates ranges/slugs
        new_pipe, new_source = params["pipeline"], params["pipeline_source"]
        if changes.get("pipeline_name"):
            new_pipe, new_source = resolve_pipeline(
                None, params["workspace"], pipeline_name=changes["pipeline_name"])
        with self._lock:
            live = self._pending_params.get(run_id)
            if live is None:
                return False
            live["config"] = new_config
            live["pipeline"] = new_pipe
            live["pipeline_source"] = new_source
            if "task" in changes:
                live["task"] = changes["task"]
        stored = self.store.get_request(run_id)
        if stored is None:
            cfg = live["config"]
            stored = {"task": live["task"], "workspace_dir": live["workspace"],
                      "max_iterations": cfg.max_iterations, "max_tokens": cfg.max_tokens,
                      "command_timeout": cfg.command_timeout,
                      "allow_push": cfg.allow_push, "open_pr": cfg.open_pr,
                      "worktree": cfg.worktree, "skip_approvals": cfg.skip_approvals,
                      "task_kind": cfg.task_kind, "pipeline_name": cfg.pipeline_name,
                      "stall_gate_after": cfg.stall_gate_after,
                      "base_branch": cfg.base_branch, "model": cfg.model}
        stored.update(changes)
        stored["pipeline_source"] = new_source
        self.store.save_request(run_id, stored)
        return True

    def promote_queued(self, run_id: str) -> bool:
        """Move a QUEUED run to the head of its workspace queue segment."""
        with self._cond:
            params = self._pending_params.get(run_id)
            if params is None:
                return False
            lock_key = params["lock_key"]
            first_idx = next(
                (i for i, rid in enumerate(self._pending)
                 if self._pending_params.get(rid, {}).get("lock_key") == lock_key),
                None)
            if first_idx is None:
                return False
            self._pending.remove(run_id)
            self._pending.insert(first_idx, run_id)
            self._cond.notify_all()
            return True

    def resume_queue(self, workspace: str | None = None) -> int:
        """Resume paused queues (one workspace, or all); return resumed pending count.

        Queues pause after a FAILED run when the project sets
        pause_queue_on_failure (see _worker).
        """
        with self._cond:
            if workspace:
                try:
                    key = str(Path(workspace).expanduser().resolve())
                except Exception:
                    key = workspace
                cleared = {key} if key in self._paused_keys else set()
                self._paused_keys.discard(key)
            else:
                cleared = set(self._paused_keys)
                self._paused_keys.clear()
            pending = [rid for rid in list(self._pending)
                       if (self._pending_params.get(rid) or {}).get("workspace") in cleared]
            self._cond.notify_all()
        if workspace:
            for key in cleared:
                self.store.resume_workspace(key)
        elif cleared:
            self.store.clear_paused_workspaces()
        for rid in pending:
            self.store.append_event(rid, "queue_resumed", {"workspace": workspace or "all"})
            event(rid, "queue_resumed", workspace=workspace or "")
        return len(pending)

    def paused_workspaces(self) -> list[str]:
        with self._lock:
            return sorted(self._paused_keys)

    def resubmit(self, run_id: str) -> str:
        """Start a new run with the exact parameters stored for *run_id*."""
        stored = self.store.get_request(run_id)
        if stored is None:
            raise ValueError(f"no stored submit parameters for run {run_id}")
        config = RunConfig(
            max_iterations=stored.get("max_iterations", 3),
            max_tokens=stored.get("max_tokens", 0),
            tool_calls_limit=stored.get("tool_calls_limit", 100),
            request_limit=stored.get("request_limit"),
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

    def _worker(self) -> None:
        """Scheduler loop: start the first pending run whose key is free."""
        while True:
            params: dict | None = None
            with self._cond:
                while params is None:
                    if self._stopping:
                        return
                    for rid in list(self._pending):
                        cand = self._pending_params.get(rid)
                        if cand is not None and cand["lock_key"] not in self._running_keys \
                                and cand["workspace"] not in self._paused_keys:
                            params = cand
                            self._pending.remove(rid)
                            self._pending_params.pop(rid, None)
                            self._running_keys[cand["lock_key"]] = rid
                            self._running_ids.add(rid)
                            break
                    if params is None:
                        self._cond.wait(timeout=0.5)
            self.store.update_run(params["run_id"], {"outcome": "RUNNING", "phase": "plan",
                                  "started_at": datetime.now(timezone.utc).isoformat()})
            outcome: str | None = None
            try:
                if self._daily_token_budget > 0 and \
                        self.store.tokens_today(params["workspace"]) >= self._daily_token_budget:
                    msg = (f"daily token budget exceeded for {params['workspace']} "
                           f"({self._daily_token_budget} tokens/day)")
                    self.store.append_event(params["run_id"], "failed", {"error": msg})
                    self.store.update_run(params["run_id"], {
                        "outcome": "FAILED", "phase": "failed", "error": msg,
                        "finished_at": datetime.now(timezone.utc).isoformat()})
                    outcome = "FAILED"
                else:
                    outcome = self._run(params)
            finally:
                if outcome == "FAILED" and params["pipeline"].project.pause_queue_on_failure:
                    self._paused_keys.add(params["workspace"])
                    self.store.pause_workspace(params["workspace"])
                    self.store.append_event(params["run_id"], "queue_paused",
                                            {"workspace": params["workspace"]})
                    event(params["run_id"], "queue_paused", workspace=params["workspace"])
                with self._cond:
                    self._running_keys.pop(params["lock_key"], None)
                    self._running_ids.discard(params["run_id"])
                    self._cond.notify_all()

    def _run(self, params: dict) -> str:
        from .dotenv import scoped_env

        run_id = params["run_id"]
        try:
            with scoped_env(params.get("env_snapshot") or {}):
                result = run_task(params["task"], params["workspace"], params["config"],
                                  roles=params["roles"], run_id=run_id,
                                  pipeline=params["pipeline"], cancel=params["cancel"],
                                  pipeline_source=params["pipeline_source"],
                                  memory_digest=params["memory_digest"],
                                  approval_waiter=params["approval_waiter"],
                                  store=self.store)
            self.store.save_result(result)
            return str(result.outcome)
        except Exception as exc:  # never let the thread die silently
            self.store.append_event(run_id, "failed", {"error": str(exc)[:300]})
            self.store.update_run(run_id, {"outcome": "FAILED", "phase": "failed", "error": str(exc)[:500]})
            return "FAILED"
        finally:
            with self._lock:
                self._tokens.pop(run_id, None)
                self._approvals.pop(run_id, None)

    def active_count(self) -> int:
        with self._lock:
            return len(self._running_ids)

    def is_active(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._running_ids

    def active_for(self, workspace_dir: str) -> str | None:
        try:
            key = str(Path(workspace_dir).expanduser().resolve())
        except Exception:
            return None
        with self._lock:
            return self._running_keys.get(key)

    def shutdown(self) -> None:
        """Mark running/queued runs interrupted; release gate waiters; stop workers."""
        with self._cond:
            self._stopping = True
            running = dict(self._running_keys)
            pending_ids = list(self._pending)
            self._pending.clear()
            self._pending_params.clear()
            waiting = list(self._approvals.values())
            self._cond.notify_all()
        for entry in waiting:  # release gate waiters so worker threads can exit
            if entry.get("decision") is None:
                entry["decision"] = "reject"
            entry["event"].set()
        for ws_key, run_id in running.items():
            self.store.append_event(run_id, "interrupted", {"workspace": ws_key})
            self.store.update_run(run_id, {"outcome": "INTERRUPTED", "phase": "failed",
                                           "error": "service shutdown before completion"})
        for run_id in pending_ids:
            # Pending rows stay QUEUED in the DB on purpose: the next
            # process re-enqueues them at startup (_resume_queued).
            self.store.append_event(run_id, "note",
                                    {"note": "queued at shutdown; resumes on restart"})
