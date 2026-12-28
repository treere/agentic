"""Run queue: FIFO per workspace, queued cancel/edit/promote, QUEUED state handling."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest

from dev_swarm.cli import main as cli_main
from dev_swarm.config import load_pipeline
from dev_swarm.executor import Executor
from dev_swarm.models import Plan, RunConfig
from dev_swarm.orchestrator import Roles
from dev_swarm.store import RunStore

PLAN_ONLY = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""

GATED_PLAN = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"
gate = true

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path, pipeline: str = PLAN_ONLY, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    (d / "pipe.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _wait_done(store: RunStore, run_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = store.get_run(run_id)
        if row and row["outcome"] not in ("RUNNING", "QUEUED"):
            return row
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} never finished: {store.get_run(run_id)}")


def _wait_queued(store: RunStore, run_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = store.get_run(run_id)
        if row and row["outcome"] == "QUEUED":
            return row
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} never QUEUED: {store.get_run(run_id)}")


def test_same_workspace_fifo_serializes_despite_pool(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    ex = Executor(store, pool_size=2, pipeline=load_pipeline(repo / "pipe.toml"))
    order: list[str] = []
    guard = threading.Lock()
    state = {"cur": 0, "max": 0}

    def plan(ctx):
        with guard:
            state["cur"] += 1
            state["max"] = max(state["max"], state["cur"])
            order.append(ctx.task)
        time.sleep(0.3)
        with guard:
            state["cur"] -= 1
        return Plan(summary=ctx.task)

    try:
        ids = [ex.submit(f"task-{i}", str(repo), roles=Roles(plan=plan)) for i in range(3)]
        for rid in ids:
            assert _wait_done(store, rid)["outcome"] == "DONE"
        assert order == ["task-0", "task-1", "task-2"]
        assert state["max"] == 1  # serialized per workspace despite pool=2
    finally:
        ex.shutdown()


def test_cross_workspace_not_blocked_by_busy_head(tmp_path: Path):
    repo_a = _repo(tmp_path, name="a")
    repo_b = _repo(tmp_path, name="b")
    store = RunStore(tmp_path / "db.sqlite")
    ex = Executor(store, pool_size=2, pipeline=load_pipeline(repo_a / "pipe.toml"))
    finished: list[str] = []

    def plan(ctx):
        if str(ctx.ws.root).endswith("/a"):
            time.sleep(1.2)
        finished.append(str(ctx.ws.root))
        return Plan(summary="p")

    try:
        ra = ex.submit("slow-a", str(repo_a), roles=Roles(plan=plan))
        rb = ex.submit("fast-b", str(repo_b), roles=Roles(plan=plan))
        assert _wait_done(store, ra)["outcome"] == "DONE"
        assert _wait_done(store, rb)["outcome"] == "DONE"
        assert finished[0].endswith("/b")  # B ran while A was still executing
    finally:
        ex.shutdown()


def test_queued_cancel_update_promote(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    ex = Executor(store, pool_size=1, pipeline=load_pipeline(repo / "pipe.toml"))
    release = threading.Event()
    started: list[str] = []

    def plan(ctx):
        started.append(ctx.task)
        if ctx.task == "first":
            release.wait(timeout=30)
        return Plan(summary=ctx.task)

    roles = Roles(plan=plan)
    try:
        first = ex.submit("first", str(repo), roles=roles)
        while not started:
            time.sleep(0.05)
        second = ex.submit("second", str(repo), roles=roles)
        third = ex.submit("third", str(repo), roles=roles)
        _wait_queued(store, second)
        _wait_queued(store, third)
        assert ex.queue_position(third) == 2
        assert ex.update_queued(third, task="third-edited", max_tokens=999) is True
        assert ex.promote_queued(third) is True
        assert ex.queue_position(third) == 1
        assert ex.cancel(second) == "cancelled"
        assert store.get_run(second)["outcome"] == "CANCELLED"
        assert ex.update_queued(second, task="nope") is False  # no longer queued
        release.set()
        assert _wait_done(store, first)["outcome"] == "DONE"
        assert _wait_done(store, third)["outcome"] == "DONE"
        assert started == ["first", "third-edited"]  # promoted + edited, second never ran
        req = store.get_request(third)
        assert req["task"] == "third-edited" and req["max_tokens"] == 999
    finally:
        release.set()
        ex.shutdown()


def test_service_queue_endpoints(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path, pipeline=GATED_PLAN, name="svc")
    (repo / ".devswarm").mkdir(exist_ok=True)
    (repo / "pipe.toml").rename(repo / ".devswarm" / "pipeline.toml")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "pipeline"], cwd=repo, check=True)

    store = RunStore(tmp_path / "svc.db")
    app = create_app(tmp_path / "svc.db")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        r1 = client.post("/runs", json={"task": "first task", "workspace_dir": str(repo)})
        assert r1.status_code == 202
        run1 = r1.json()["run_id"]
        # wait until run1 is gated (RUNNING + awaiting approval)
        deadline = time.time() + 30
        while time.time() < deadline:
            rec = client.get(f"/runs/{run1}").json()
            if rec.get("awaiting_approval"):
                break
            time.sleep(0.2)
        assert rec.get("awaiting_approval") == "plan"

        r2 = client.post("/runs", json={"task": "second task", "workspace_dir": str(repo)})
        assert r2.status_code == 202  # queued, not 409
        run2 = r2.json()["run_id"]
        rec2 = client.get(f"/runs/{run2}").json()
        assert rec2["outcome"] == "QUEUED" and rec2["queue_position"] == 1

        queue = client.get("/queue").json()["queue"]
        assert [e["run_id"] for e in queue] == [run2]

        patched = client.patch(f"/runs/{run2}", json={"task": "second task edited"})
        assert patched.status_code == 200
        assert client.post(f"/runs/{run2}/promote").status_code == 200
        assert client.post(f"/runs/{run1}/promote").status_code == 409  # not queued

        assert client.post(f"/runs/{run1}/approve", json={"decision": "approve"}).status_code == 200
        assert _wait_done(store, run1)["outcome"] == "DONE"
        # run2 now starts and hits its own plan gate: approve it too
        deadline = time.time() + 30
        while time.time() < deadline:
            rec2 = client.get(f"/runs/{run2}").json()
            if rec2.get("awaiting_approval"):
                break
            time.sleep(0.2)
        assert rec2.get("awaiting_approval") == "plan"
        assert client.post(f"/runs/{run2}/approve", json={"decision": "approve"}).status_code == 200
        assert _wait_done(store, run2)["outcome"] == "DONE"
        plan2 = client.get(f"/runs/{run2}").json()["plan"]
        assert "second task edited" in plan2["summary"]
    finally:
        app.state.executor.shutdown()


def test_queued_rows_are_non_terminal_for_stats_and_prune(tmp_path: Path):
    from dev_swarm.stats import compute_stats

    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("old-done", "t", "/tmp/ws", outcome="DONE")
    store.update_run("old-done", {"created_at": "2020-01-01T00:00:00+00:00",
                                  "finished_at": "2020-01-01T00:00:01+00:00"})
    store.create_run("old-queued", "t", "/tmp/ws", outcome="QUEUED")
    store.update_run("old-queued", {"created_at": "2020-01-01T00:00:00+00:00"})
    stats = compute_stats(store)
    assert stats["runs"] == 2 and stats["terminal"] == 1  # queued not terminal
    deleted, _ = store.delete_runs_older_than("2021-01-01T00:00:00+00:00")
    assert deleted == 1
    assert store.get_run("old-queued") is not None
    assert store.get_run("old-done") is None


def test_cli_queue_lists_db(tmp_path: Path, capsys: pytest.CaptureFixture):
    db = tmp_path / "cli.db"
    store = RunStore(db)
    store.create_run("qrun123456", "queued task", "/tmp/ws", outcome="QUEUED")
    assert cli_main(["queue", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "qrun123456" in out and "#1" in out


def test_queue_endpoint_requires_token(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    app = create_app(tmp_path / "auth.db", pool_size=1, auth_token="s3cret")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        assert client.get("/queue").status_code == 401
        ok = client.get("/queue", headers={"x-devswarm-token": "s3cret"})
        assert ok.status_code == 200 and ok.json()["queue"] == []
    finally:
        app.state.executor.shutdown()


def test_queue_resume_endpoint_and_auth(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    app = create_app(tmp_path / "resume.db", pool_size=1, auth_token="s3cret")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        assert client.post("/queue/resume", json={}).status_code == 401  # /queue/* is guarded too
        ok = client.post("/queue/resume", json={}, headers={"x-devswarm-token": "s3cret"})
        assert ok.status_code == 200 and ok.json()["resumed"] == 0
    finally:
        app.state.executor.shutdown()


def test_queue_returns_full_multiline_task(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path, pipeline=GATED_PLAN, name="multiline")
    (repo / ".devswarm").mkdir(exist_ok=True)
    (repo / "pipe.toml").rename(repo / ".devswarm" / "pipeline.toml")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "pipeline"], cwd=repo, check=True)

    store = RunStore(tmp_path / "ml.db")
    app = create_app(tmp_path / "ml.db")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        r1 = client.post("/runs", json={"task": "first", "workspace_dir": str(repo)})
        run1 = r1.json()["run_id"]
        deadline = time.time() + 30
        while time.time() < deadline:
            if client.get(f"/runs/{run1}").json().get("awaiting_approval"):
                break
            time.sleep(0.2)
        long_task = "first line\n- bullet one\n- bullet two\n" + "x" * 200
        r2 = client.post("/runs", json={"task": long_task, "workspace_dir": str(repo)})
        assert r2.status_code == 202
        entries = {e["run_id"]: e for e in client.get("/queue").json()["queue"]}
        assert entries[r2.json()["run_id"]]["task"] == long_task  # not truncated at 120
        assert client.post(f"/runs/{run1}/approve", json={"decision": "approve"}).status_code == 200
        assert _wait_done(store, run1)["outcome"] == "DONE"
        run2 = r2.json()["run_id"]
        deadline = time.time() + 30
        while time.time() < deadline:
            if client.get(f"/runs/{run2}").json().get("awaiting_approval"):
                break
            time.sleep(0.2)
        assert client.post(f"/runs/{run2}/approve", json={"decision": "approve"}).status_code == 200
        assert _wait_done(store, run2)["outcome"] == "DONE"
    finally:
        app.state.executor.shutdown()
