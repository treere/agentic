"""Human approval gates: config, orchestrator decisions, service + MCP flows."""

from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from dev_swarm.agents.base import AgentContext  # noqa: F401  (kept for parity with other suites)
from dev_swarm.config import load_pipeline
from dev_swarm.models import CodeChange, Plan, RunConfig, TestReport
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.store import RunStore

GATED_PIPELINE = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[agents]]
name = "integrator"
role = "integrator"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[[steps]]
name = "integrate"
uses = "agent.integrator"
gate = true

[done_when]
plan = true
tests_passed = false
approved = false
committed = true
"""

GATE_ON_PLAN = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[steps]]
name = "plan"
uses = "agent.planner"
gate = true
{extra}
[[steps]]
name = "implement"
uses = "agent.coder"

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path, pipeline: str = GATED_PIPELINE, name: str = "r") -> Path:
    d = tmp_path / name
    (d / ".devswarm").mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("one\n")
    (d / ".devswarm" / "pipeline.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _wait_for(fn, timeout: float = 60.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.15)
    raise AssertionError("condition never met")


def _fake_roles() -> Roles:
    return Roles(
        plan=lambda ctx: Plan(summary="p"),
        code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=["f.txt"]),
    )


def _run_direct(tmp_path: Path, pipeline_text: str, waiter=None, cancel=None, name: str = "r"):
    d = _repo(tmp_path, name=name)
    cfg = tmp_path / "pipe.toml"
    cfg.write_text(pipeline_text)
    return run_pipeline("t", str(d), RunConfig(), load_pipeline(cfg),
                        roles=_fake_roles(), cancel=cancel, approval_waiter=waiter)


# -- config validation ---------------------------------------------------------

def test_gate_config_validation(tmp_path: Path):
    bad = tmp_path / "bad.toml"
    bad.write_text(GATE_ON_PLAN.format(extra="gate_timeout = -1\n"))
    with pytest.raises(ValueError, match="gate_timeout"):
        load_pipeline(bad)
    bad.write_text(GATE_ON_PLAN.format(extra='gate_on_timeout = "bogus"\n'))
    with pytest.raises(ValueError):
        load_pipeline(bad)


# -- orchestrator decisions ------------------------------------------------------

def test_gate_approve_proceeds(tmp_path: Path):
    seen = []

    def waiter(run_id, step):
        seen.append((run_id, step.name))
        return "approve"

    result = _run_direct(tmp_path, GATE_ON_PLAN.format(extra=""), waiter=waiter)
    assert result.outcome == "DONE"
    assert seen and seen[0][1] == "plan"


def test_gate_reject_fails_naming_step(tmp_path: Path):
    result = _run_direct(tmp_path, GATE_ON_PLAN.format(extra=""),
                         waiter=lambda rid, step: "reject")
    assert result.outcome == "FAILED"
    assert "approval rejected at step 'plan'" in result.error


def test_gate_timeout_abort_and_approve(tmp_path: Path):
    aborted = _run_direct(tmp_path, GATE_ON_PLAN.format(extra="gate_timeout = 5\n"),
                          waiter=lambda rid, step: "timeout")
    assert aborted.outcome == "FAILED" and "timed out" in aborted.error

    approved = _run_direct(tmp_path, GATE_ON_PLAN.format(extra='gate_timeout = 5\ngate_on_timeout = "approve"\n'),
                           waiter=lambda rid, step: "timeout", name="r2")
    assert approved.outcome == "DONE"


def test_gate_without_waiter_fails_loudly(tmp_path: Path):
    result = _run_direct(tmp_path, GATE_ON_PLAN.format(extra=""), waiter=None)
    assert result.outcome == "FAILED"
    assert "no approver" in result.error


def test_gate_cancel_wins(tmp_path: Path):
    cancel = threading.Event()

    def waiter(run_id, step):
        cancel.set()
        return "reject"

    result = _run_direct(tmp_path, GATE_ON_PLAN.format(extra=""), waiter=waiter, cancel=cancel)
    assert result.outcome == "CANCELLED"


def test_ungated_pipeline_needs_no_waiter(tmp_path: Path):
    result = _run_direct(tmp_path, GATE_ON_PLAN.format(extra="").replace("gate = true\n", ""),
                         waiter=None)
    assert result.outcome == "DONE"


# -- service end-to-end -----------------------------------------------------------

def test_service_gate_pause_and_approve(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    app = create_app(tmp_path / "db.sqlite")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        resp = client.post("/runs", json={"task": "gated work", "workspace_dir": str(repo)})
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]

        def pending():
            r = client.get(f"/runs/{run_id}")
            return r.json() if r.status_code == 200 and r.json().get("awaiting_approval") else None

        waiting = _wait_for(pending)
        assert waiting["awaiting_approval"] == "integrate"
        assert client.post("/runs/nope123/approve", json={"decision": "approve"}).status_code == 404

        assert client.post(f"/runs/{run_id}/approve", json={"decision": "approve"}).status_code == 200

        def done():
            row = store.get_run(run_id)
            return row if row and row["outcome"] not in ("RUNNING", "QUEUED") else None

        row = _wait_for(done)
        assert row["outcome"] == "DONE"
        kinds = [e["kind"] for e in store.all_events(run_id)]
        assert "approval_requested" in kinds and "approval_granted" in kinds
        # second approve: run no longer waiting
        assert client.post(f"/runs/{run_id}/approve", json={"decision": "approve"}).status_code == 409
    finally:
        app.state.executor.shutdown()


def test_service_reject_fails_run(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path, name="r2")
    store = RunStore(tmp_path / "db2.sqlite")
    app = create_app(tmp_path / "db2.sqlite")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        run_id = client.post("/runs", json={"task": "gated work", "workspace_dir": str(repo)}).json()["run_id"]

        def pending():
            r = client.get(f"/runs/{run_id}")
            return r.json() if r.status_code == 200 and r.json().get("awaiting_approval") else None

        _wait_for(pending)
        assert client.post(f"/runs/{run_id}/approve", json={"decision": "reject"}).status_code == 200

        def terminal():
            row = store.get_run(run_id)
            return row if row and row["outcome"] not in ("RUNNING", "QUEUED") else None

        row = _wait_for(terminal)
        assert row["outcome"] == "FAILED"
        assert "approval rejected" in row["error"]
        branch = subprocess.run(["git", "branch", "--list", f"agent/{run_id}*"],
                                cwd=repo, capture_output=True, text=True).stdout
        assert branch.strip() == ""  # integrator never ran: nothing committed
    finally:
        app.state.executor.shutdown()


def test_service_skip_approvals_auto_approves(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path, name="r3")
    store = RunStore(tmp_path / "db3.sqlite")
    app = create_app(tmp_path / "db3.sqlite")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        run_id = client.post("/runs", json={
            "task": "gated work", "workspace_dir": str(repo), "skip_approvals": True}).json()["run_id"]

        def done():
            row = store.get_run(run_id)
            return row if row and row["outcome"] not in ("RUNNING", "QUEUED") else None

        row = _wait_for(done)
        assert row["outcome"] == "DONE"
        granted = [e for e in store.all_events(run_id) if e["kind"] == "approval_granted"]
        assert granted and json.loads(granted[0]["payload"]).get("auto") is True
    finally:
        app.state.executor.shutdown()


# -- MCP control plane --------------------------------------------------------------

def test_mcp_run_approve_releases_gate(tmp_path: Path):
    from dev_swarm.executor import Executor
    from dev_swarm.mcp_server import ControlPlane, create_mcp_server

    repo = _repo(tmp_path, name="r4")
    store = RunStore(tmp_path / "mcp.db")
    plane = ControlPlane(store, Executor(store), [str(tmp_path)])
    try:
        run_id = plane.run_submit("gated work", str(repo))["run_id"]

        def pending():
            status = plane.run_status(run_id)
            return status if status.get("awaiting_approval") else None

        assert _wait_for(pending)["awaiting_approval"] == "integrate"
        assert plane.run_approve(run_id, "approve")["decision"] == "approve"
        with pytest.raises(ValueError, match="not waiting"):
            plane.run_approve(run_id, "approve")

        def done():
            row = store.get_run(run_id)
            return row if row and row["outcome"] not in ("RUNNING", "QUEUED") else None

        assert _wait_for(done)["outcome"] == "DONE"
    finally:
        plane.executor.shutdown()

    server = create_mcp_server(tmp_path / "proto.db", allowed_roots=[str(tmp_path)])

    async def _names():
        return {t.name for t in await server.list_tools()}

    assert "run_approve" in asyncio.run(_names())
    server._devswarm_plane.executor.shutdown()
