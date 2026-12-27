"""started_at: execution duration excludes queue wait."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

from dev_swarm.config import load_pipeline
from dev_swarm.executor import Executor
from dev_swarm.models import Plan
from dev_swarm.orchestrator import Roles
from dev_swarm.projects import present_summary
from dev_swarm.stats import compute_stats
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


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "r"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    (d / "pipe.toml").write_text(PLAN_ONLY)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def test_store_started_at_defaults(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("q1", "t", "/tmp/ws", outcome="QUEUED")
    assert store.get_run("q1")["started_at"] is None
    store.create_run("r1", "t", "/tmp/ws")  # RUNNING default
    row = store.get_run("r1")
    assert row["started_at"] == row["created_at"]
    assert present_summary(row)["started_at"] == row["started_at"]


def test_stats_execution_duration_excludes_queue_wait(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("r1", "t", "/tmp/ws", outcome="QUEUED")
    store.update_run("r1", {
        "outcome": "DONE",
        "created_at": "2026-01-01T00:00:00+00:00",
        "started_at": "2026-01-01T00:01:30+00:00",   # waited 90s in queue
        "finished_at": "2026-01-01T00:01:40+00:00",  # executed 10s
    })
    stats = compute_stats(store)
    assert stats["avg_duration_s"] == 10.0
    assert stats["avg_queue_wait_s"] == 90.0
    assert stats["queue_waits_n"] == 1


def test_executor_stamps_started_at_after_queue_wait(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    ex = Executor(store, pool_size=1, pipeline=load_pipeline(repo / "pipe.toml"))
    release = threading.Event()
    entered = threading.Event()

    def plan(ctx):
        if ctx.task == "first":
            entered.set()
            release.wait(timeout=30)
        return Plan(summary=ctx.task)

    try:
        first = ex.submit("first", str(repo), roles=Roles(plan=plan))
        assert entered.wait(timeout=10)
        second = ex.submit("second", str(repo), roles=Roles(plan=plan))
        deadline = time.time() + 10
        while time.time() < deadline and store.get_run(second)["outcome"] != "QUEUED":
            time.sleep(0.05)
        queued_row = store.get_run(second)
        assert queued_row["outcome"] == "QUEUED"
        assert queued_row["started_at"] is None
        release.set()
        for rid in (first, second):
            deadline = time.time() + 30
            while time.time() < deadline:
                row = store.get_run(rid)
                if row["outcome"] not in ("RUNNING", "QUEUED"):
                    break
                time.sleep(0.1)
            assert row["outcome"] == "DONE", row
        row2 = store.get_run(second)
        assert row2["started_at"] is not None
        assert row2["started_at"] > row2["created_at"]  # started only after first finished
        assert row2["finished_at"] >= row2["started_at"]
    finally:
        release.set()
        ex.shutdown()
