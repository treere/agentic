"""dev-swarm as an MCP server: control plane tools/resources for MCP clients.

Wraps the same Executor/store the HTTP service uses, with identical safety
semantics (workspace allowlist, git-repo validation, busy lock, safe defaults).
The MCP SDK import is lazy: importing this module never requires `mcp`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import observability
from .config import PipelineConfig, load_pipeline
from .executor import Executor
from .models import RunConfig
from .orchestrator import WorkspaceBusyError
from .projects import (collect_branch_diff, present_run, present_summary, project_id,
                         summarize_projects, validate_workspace)
from .stats import compute_stats, parse_time
from .store import RunStore
from .workspace import Workspace


class MCPUnavailable(RuntimeError):
    """The `mcp` SDK is not installed; message carries the install hint."""


def _attach_store_sink(store: RunStore) -> None:
    """Persist observability events into this plane's store (shared helper)."""
    observability.attach_event_store(store)


class ControlPlane:
    """Transport-independent control operations (directly unit-testable)."""

    def __init__(self, store: RunStore, executor: Executor, roots: list[str]):
        self.store = store
        self.executor = executor
        self.roots = roots
        _attach_store_sink(store)

    # -- projects ---------------------------------------------------------
    def projects_list(self) -> list[dict[str, Any]]:
        return summarize_projects(self.store, self.roots)

    def _resolve_project_path(self, project_id_value: str | None, workspace: str | None) -> str:
        if workspace:
            return str(Path(workspace).expanduser().resolve())
        if project_id_value:
            for p in self.projects_list():
                if p["id"] == project_id_value:
                    return p["path"]
            raise ValueError(f"unknown project id: {project_id_value}")
        raise ValueError("project_id or workspace is required")

    def project_runs(self, project_id: str | None = None, workspace: str | None = None,
                     limit: int = 100) -> list[dict[str, Any]]:
        path = self._resolve_project_path(project_id, workspace)
        rows = self.store.list_runs_filtered(workspace_exact=path, limit=limit)
        return [present_summary(r) for r in rows]

    # -- runs -------------------------------------------------------------
    def run_submit(self, task: str, workspace: str, max_iterations: int = 3,
                   max_tokens: int = 0, tool_calls_limit: int = 100, request_limit: int | None = None, command_timeout: float = 120.0,
                   allow_push: bool = False, open_pr: bool = False,
                   worktree: bool = False, skip_approvals: bool = False,
                   task_kind: str = "auto", pipeline_name: str = "", stall_gate_after: int = 0,
                   base_branch: str = "",
                   model: str | None = None) -> dict[str, Any]:
        ws = validate_workspace(workspace, self.roots)
        config = RunConfig(max_iterations=max_iterations, max_tokens=max_tokens,
                           tool_calls_limit=tool_calls_limit, request_limit=request_limit,
                           command_timeout=command_timeout, allow_push=allow_push,
                           open_pr=open_pr, worktree=worktree, skip_approvals=skip_approvals,
                           task_kind=task_kind, pipeline_name=pipeline_name,
                           stall_gate_after=stall_gate_after,
                           base_branch=base_branch,
                           model=model)
        request = {"task": task, "workspace_dir": str(ws.root),
                   "max_iterations": max_iterations, "max_tokens": max_tokens, "tool_calls_limit": tool_calls_limit, "request_limit": request_limit,
                   "command_timeout": command_timeout, "allow_push": allow_push,
                   "open_pr": open_pr, "worktree": worktree, "skip_approvals": skip_approvals,
                   "task_kind": task_kind, "pipeline_name": pipeline_name, "stall_gate_after": stall_gate_after,
                   "base_branch": base_branch, "model": model}
        try:
            run_id = self.executor.submit(task, str(ws.root), config, request=request)
        except WorkspaceBusyError as exc:
            raise ValueError(str(exc)) from exc
        return {"run_id": run_id}

    def run_status(self, run_id: str) -> dict[str, Any]:
        row = self.store.get_run(run_id)
        if row is None:
            raise ValueError(f"unknown run id: {run_id}")
        out = present_run(row)
        out["active"] = self.executor.is_active(run_id)
        out["awaiting_approval"] = self.executor.pending_approval(run_id)
        return out

    def run_events(self, run_id: str, limit: int = 100, after_id: int = 0) -> list[dict[str, Any]]:
        if self.store.get_run(run_id) is None:
            raise ValueError(f"unknown run id: {run_id}")
        out = []
        for ev in self.store.get_events(run_id, after_id=after_id, limit=max(1, min(limit, 500))):
            payload = ev.get("payload")
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except Exception:
                    pass
            out.append({"id": ev["id"], "kind": ev["kind"], "payload": payload, "ts": ev["ts"]})
        return out

    def run_retry(self, run_id: str) -> dict[str, Any]:
        if self.store.get_run(run_id) is None:
            raise ValueError(f"unknown run id: {run_id}")
        stored = self.store.get_request(run_id)
        if stored is None:
            raise ValueError(f"no stored submit parameters for run {run_id}")
        validate_workspace(stored["workspace_dir"], self.roots)
        try:
            new_id = self.executor.resubmit(run_id)
        except WorkspaceBusyError as exc:
            raise ValueError(str(exc)) from exc
        return {"run_id": new_id}

    def memory_list(self, project_id: str | None = None, workspace: str | None = None,
                    limit: int = 100) -> list[dict[str, Any]]:
        path = self._resolve_project_path(project_id, workspace)
        return self.store.list_memory(path, limit=max(1, min(limit, 500)))

    def queue_list(self) -> list[dict[str, Any]]:
        return self.executor.queue_snapshot()

    def queue_update(self, run_id: str, **changes: Any) -> dict[str, Any]:
        if self.store.get_run(run_id) is None:
            raise ValueError(f"unknown run id: {run_id}")
        if not self.executor.update_queued(run_id, **changes):
            raise ValueError(f"run {run_id} is not queued")
        return {"run_id": run_id, "queued": True}

    def queue_promote(self, run_id: str) -> dict[str, Any]:
        if self.store.get_run(run_id) is None:
            raise ValueError(f"unknown run id: {run_id}")
        if not self.executor.promote_queued(run_id):
            raise ValueError(f"run {run_id} is not queued")
        return {"run_id": run_id, "promoted": True}

    def memory_delete(self, entry_id: int, project_id: str | None = None,
                      workspace: str | None = None) -> dict[str, Any]:
        path = self._resolve_project_path(project_id, workspace)
        if not self.store.delete_memory(entry_id, path):
            raise ValueError(f"unknown memory entry: {entry_id}")
        return {"deleted": entry_id}

    def run_approve(self, run_id: str, decision: str) -> dict[str, Any]:
        if decision not in ("approve", "reject"):
            raise ValueError(f"decision must be 'approve' or 'reject', got {decision!r}")
        if self.store.get_run(run_id) is None:
            raise ValueError(f"unknown run id: {run_id}")
        if not self.executor.approve(run_id, decision == "approve"):
            raise ValueError(f"run {run_id} is not waiting at an approval gate")
        return {"run_id": run_id, "decision": decision}

    def run_cancel(self, run_id: str) -> dict[str, Any]:
        row = self.store.get_run(run_id)
        if row is None:
            raise ValueError(f"unknown run id: {run_id}")
        if row["outcome"] not in ("RUNNING", "QUEUED"):
            raise ValueError(f"run {run_id} already terminal ({row['outcome']})")
        status = self.executor.cancel(run_id)
        if status:
            return {"run_id": run_id, "status": status}
        self.executor.close_stale(run_id)
        return {"run_id": run_id, "status": "cancelled"}

    def run_diff(self, run_id: str) -> dict[str, Any]:
        row = self.store.get_run(run_id)
        if row is None:
            raise ValueError(f"unknown run id: {run_id}")
        return collect_branch_diff(row)

    def stats_summary(self, workspace: str | None = None, since: str | None = None,
                      until: str | None = None) -> dict[str, Any]:
        return compute_stats(self.store, workspace_like=workspace,
                             since=parse_time(since) if since else None,
                             until=parse_time(until) if until else None)


def _mcp_server_class():
    try:  # mcp >= 2
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError as exc:
        raise MCPUnavailable(
            "MCP support is not installed. Install it with: pip install mcp"
        ) from exc


def _read_only_annotations():
    try:
        from mcp.types import ToolAnnotations

        return ToolAnnotations(read_only_hint=True)
    except Exception:
        return None


def create_mcp_server(store_path: str | Path = ".dev_swarm.db",
                      allowed_roots: list[str] | None = None,
                      config_path: str | None = None,
                      pool_size: int = 4):
    """Build the FastMCP/MCPServer instance with all tools/resources registered."""
    server_cls = _mcp_server_class()
    store = RunStore(store_path)
    store.interrupt_stale_runs(os.getpid(), datetime.now(timezone.utc).isoformat())
    pipeline: PipelineConfig | None = None
    source = "default"
    if config_path:
        try:
            pipeline = load_pipeline(config_path, source=config_path)
        except ValueError as exc:
            raise RuntimeError(f"invalid pipeline config: {exc}") from exc
        source = f"explicit:{config_path}"
    roots = [str(Path(r).expanduser().resolve()) for r in (allowed_roots or [])]
    executor = Executor(store, pool_size=pool_size, pipeline=pipeline, pipeline_source=source)
    plane = ControlPlane(store, executor, roots)

    mcp = server_cls("dev-swarm")
    ro = _read_only_annotations()

    def tool(*, read_only: bool = False):
        def decorator(fn):
            if ro is not None and read_only:
                return mcp.tool(annotations=ro)(fn)
            return mcp.tool()(fn)

        return decorator

    @tool(read_only=True)
    def projects_list() -> list[dict[str, Any]]:
        """List known projects (scan of allowed roots + run history) with run summaries."""
        return plane.projects_list()

    @tool(read_only=True)
    def project_runs(project_id: str | None = None, workspace: str | None = None,
                     limit: int = 100) -> list[dict[str, Any]]:
        """List newest-first run summaries for one project (by project_id or workspace path)."""
        return plane.project_runs(project_id=project_id, workspace=workspace, limit=limit)

    @tool()
    def run_submit(task: str, workspace: str, max_iterations: int = 3, max_tokens: int = 0, tool_calls_limit: int = 100, request_limit: int | None = None,
                   command_timeout: float = 120.0, allow_push: bool = False,
                   open_pr: bool = False, worktree: bool = False, skip_approvals: bool = False,
                   task_kind: str = "auto", pipeline_name: str = "", stall_gate_after: int = 0,
                   base_branch: str = "",
                   model: str | None = None) -> dict[str, Any]:
        """Submit a task to a workspace; returns the new run_id immediately."""
        return plane.run_submit(task, workspace, max_iterations=max_iterations,
                                max_tokens=max_tokens, tool_calls_limit=tool_calls_limit, request_limit=request_limit,
                                command_timeout=command_timeout,
                                allow_push=allow_push, open_pr=open_pr, worktree=worktree,
                                skip_approvals=skip_approvals, task_kind=task_kind,
                                pipeline_name=pipeline_name, stall_gate_after=stall_gate_after,
                                base_branch=base_branch, model=model)

    @tool(read_only=True)
    def run_status(run_id: str) -> dict[str, Any]:
        """Full record for one run (outcome, phases, verdicts, integration, active flag)."""
        return plane.run_status(run_id)

    @tool(read_only=True)
    def run_events(run_id: str, limit: int = 100, after_id: int = 0) -> list[dict[str, Any]]:
        """Stored events for a run, oldest first, up to limit (after_id for paging)."""
        return plane.run_events(run_id, limit=limit, after_id=after_id)

    @tool()
    def run_retry(run_id: str) -> dict[str, Any]:
        """Resubmit a finished run with its stored parameters; returns the new run_id."""
        return plane.run_retry(run_id)

    @tool(read_only=True)
    def memory_list(project_id: str | None = None, workspace: str | None = None,
                    limit: int = 100) -> list[dict[str, Any]]:
        """List a project's memory entries, newest first (bounded)."""
        return plane.memory_list(project_id=project_id, workspace=workspace, limit=limit)

    @tool()
    def memory_delete(entry_id: int, project_id: str | None = None,
                      workspace: str | None = None) -> dict[str, Any]:
        """Delete one project-memory entry by id (workspace-scoped)."""
        return plane.memory_delete(entry_id, project_id=project_id, workspace=workspace)

    @tool(read_only=True)
    def queue_list() -> list[dict[str, Any]]:
        """List QUEUED runs in FIFO order with per-workspace positions."""
        return plane.queue_list()

    @tool()
    def queue_update(run_id: str, task: str | None = None, max_iterations: int | None = None,
                     max_tokens: int | None = None, tool_calls_limit: int | None = None, request_limit: int | None = None,
                     command_timeout: float | None = None,
                     allow_push: bool | None = None, open_pr: bool | None = None,
                     skip_approvals: bool | None = None, task_kind: str | None = None,
                     pipeline_name: str | None = None, model: str | None = None,
                     stall_gate_after: int | None = None) -> dict[str, Any]:
        """Edit a QUEUED run's mutable submit parameters before it starts."""
        changes = {k: v for k, v in {
            "task": task, "max_iterations": max_iterations, "max_tokens": max_tokens, "tool_calls_limit": tool_calls_limit, "request_limit": request_limit,
            "command_timeout": command_timeout, "allow_push": allow_push,
            "open_pr": open_pr, "skip_approvals": skip_approvals, "task_kind": task_kind,
            "pipeline_name": pipeline_name, "model": model,
            "stall_gate_after": stall_gate_after}.items() if v is not None}
        return plane.queue_update(run_id, **changes)

    @tool()
    def queue_promote(run_id: str) -> dict[str, Any]:
        """Move a QUEUED run to the head of its workspace queue."""
        return plane.queue_promote(run_id)

    @tool()
    def run_approve(run_id: str, decision: str) -> dict[str, Any]:
        """Resolve a pending approval gate with decision 'approve' or 'reject'."""
        return plane.run_approve(run_id, decision)

    @tool()
    def run_cancel(run_id: str) -> dict[str, Any]:
        """Cooperatively cancel an active run."""
        return plane.run_cancel(run_id)

    @tool(read_only=True)
    def run_diff(run_id: str) -> dict[str, Any]:
        """Branch diff (file stats + truncated unified diff) for a committed run."""
        return plane.run_diff(run_id)

    @tool(read_only=True)
    def stats_summary(workspace: str | None = None, since: str | None = None,
                      until: str | None = None) -> dict[str, Any]:
        """Aggregate outcome/iteration/duration/token statistics over recorded runs."""
        return plane.stats_summary(workspace=workspace, since=since, until=until)

    @mcp.resource("devswarm://projects")
    def projects_resource() -> str:
        """All known projects with run summaries."""
        return json.dumps(plane.projects_list())

    @mcp.resource("devswarm://projects/{project_id}/runs")
    def project_runs_resource(project_id: str) -> str:
        """Newest-first run summaries for one project."""
        return json.dumps(plane.project_runs(project_id=project_id))

    @mcp.resource("devswarm://runs/{run_id}")
    def run_resource(run_id: str) -> str:
        """Full record for one run."""
        return json.dumps(plane.run_status(run_id))

    @mcp.resource("devswarm://runs/{run_id}/events")
    def run_events_resource(run_id: str) -> str:
        """Stored events for one run, oldest first."""
        return json.dumps(plane.run_events(run_id))

    mcp._devswarm_plane = plane  # exposed for tests/diagnostics
    return mcp


def serve(db: str = ".dev_swarm.db", allowed_roots: list[str] | None = None,
          config_path: str | None = None, transport: str = "stdio",
          host: str = "127.0.0.1", port: int = 8766) -> None:
    if transport not in ("stdio", "http"):
        raise ValueError(f"unknown transport: {transport!r} (expected stdio or http)")
    if transport == "http" and host not in ("127.0.0.1", "localhost", "::1"):
        # The HTTP transport has no auth: a network bind would hand run
        # submission (command execution in workspaces) to the whole LAN.
        raise ValueError("refusing non-loopback MCP HTTP bind (no auth); use stdio or a loopback host")
    server = create_mcp_server(db, allowed_roots=allowed_roots, config_path=config_path)
    try:
        if transport == "http":
            try:
                server.run(transport="streamable-http", host=host, port=port)
            except TypeError:
                server.run(transport="http", host=host, port=port)
        else:
            server.run(transport="stdio")
    finally:
        server._devswarm_plane.executor.shutdown()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="dev-swarm-mcp", description="dev-swarm MCP control server.")
    p.add_argument("--db", default=".dev_swarm.db")
    p.add_argument("--allowed-root", action="append", default=[])
    p.add_argument("--config", default=None)
    p.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8766)
    args = p.parse_args(argv)
    try:
        serve(db=args.db, allowed_roots=args.allowed_root or None, config_path=args.config,
              transport=args.transport, host=args.host, port=args.port)
    except MCPUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (RuntimeError, ValueError) as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
