"""Task classification + when-routing: classifier, parser, orchestrator, parity."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest

from dev_swarm.agents.planner import classify_task
from dev_swarm.config import eval_when, load_pipeline
from dev_swarm.models import CodeChange, Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.store import RunStore

ROUTING_PIPELINE = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "bugstep"
uses = "command"
argv = ["python3", "mark_bug.py"]
when = 'kind == "bugfix"'

[[steps]]
name = "featstep"
uses = "command"
argv = ["python3", "mark_feat.py"]
when = 'kind == "feature"'

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path, pipeline: str = ROUTING_PIPELINE, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("one\n")
    (d / "mark_bug.py").write_text("open('bug_ran.txt', 'w').write('1')\n")
    (d / "mark_feat.py").write_text("open('feat_ran.txt', 'w').write('1')\n")
    (d / "pipe.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _run(tmp_path: Path, kind: str, name: str = "r", config: RunConfig | None = None,
         waiter=None, pipeline: str = ROUTING_PIPELINE):
    d = _repo(tmp_path, pipeline=pipeline, name=name)
    roles = Roles(plan=lambda ctx: Plan(summary="p", kind=kind))
    result = run_pipeline("fix the crash" if kind == "bugfix" else "add a thing",
                          str(d), config or RunConfig(), load_pipeline(d / "pipe.toml"),
                          roles=roles, approval_waiter=waiter)
    return d, result


# -- classifier -----------------------------------------------------------------

def test_classify_task_keywords():
    assert classify_task("Bugfix: price returns 240") == "bugfix"
    assert classify_task("Fix crash in login") == "bugfix"
    assert classify_task("the test fails with an exception") == "bugfix"
    assert classify_task("Add dark mode") == "feature"
    assert classify_task("Update the README documentation") == "docs"
    assert classify_task("Refactor the parser") == "refactor"
    assert classify_task("Bump deps to latest") == "chore"


def test_legacy_plan_defaults_to_feature():
    assert Plan.model_validate({"summary": "old"}).kind == "feature"


# -- when parser / evaluator ------------------------------------------------------

@pytest.mark.parametrize("expr,kind,expected", [
    ('kind == "bugfix"', "bugfix", True),
    ('kind == "bugfix"', "feature", False),
    ('kind != "docs"', "feature", True),
    ('kind in ["feature", "refactor"]', "refactor", True),
    ('kind not in ["feature", "refactor"]', "docs", True),
    ('kind == "bugfix" or kind == "docs"', "docs", True),
    ('not (kind == "bugfix")', "feature", True),
    ('kind == "bugfix" and not (kind == "docs")', "bugfix", True),
])
def test_eval_when(expr, kind, expected):
    assert eval_when(expr, kind) is expected


@pytest.mark.parametrize("expr", [
    'kind == "bugffix"',
    'kind === "bugfix"',
    'foo == "bugfix"',
    '__import__("os")',
    'kind == 3',
    'other_thing == "bugfix"',
])
def test_when_validation_rejects(tmp_path: Path, expr: str):
    cfg = tmp_path / "bad.toml"
    cfg.write_text(ROUTING_PIPELINE.replace('kind == "bugfix"', expr, 1))
    with pytest.raises(ValueError):
        load_pipeline(cfg)


# -- routing ------------------------------------------------------------------------

def test_bugfix_and_feature_take_disjoint_paths(tmp_path: Path):
    d1, r1 = _run(tmp_path, "bugfix", name="bug")
    assert r1.outcome == "DONE"
    assert (d1 / "bug_ran.txt").exists() and not (d1 / "feat_ran.txt").exists()

    d2, r2 = _run(tmp_path, "feature", name="feat")
    assert r2.outcome == "DONE"
    assert (d2 / "feat_ran.txt").exists() and not (d2 / "bug_ran.txt").exists()


def test_override_beats_planner(tmp_path: Path):
    d, result = _run(tmp_path, "feature", name="ovr",
                     config=RunConfig(task_kind="bugfix"))
    assert result.outcome == "DONE"
    assert (d / "bug_ran.txt").exists() and not (d / "feat_ran.txt").exists()


def test_retry_into_skipped_branch_flows_forward(tmp_path: Path):
    pipeline = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "featonly"
uses = "command"
argv = ["python3", "mark_feat.py"]
when = 'kind == "feature"'

[[steps]]
name = "risky"
uses = "command"
argv = ["python3", "count.py"]
on_fail = "retry_step"
retry = 1
retry_from = "featonly"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""
    d = _repo(tmp_path, pipeline=pipeline, name="retry")
    (d / "count.py").write_text(
        "open('counter.txt', 'a').write('x')\nimport sys; sys.exit(1)\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "count"], cwd=d, check=True)
    roles = Roles(plan=lambda ctx: Plan(summary="p", kind="bugfix"))
    result = run_pipeline("fix crash", str(d), RunConfig(),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "FAILED"  # risky always exits 1
    assert (d / "counter.txt").read_text() == "xx"  # initial run + one retry
    assert not (d / "feat_ran.txt").exists()  # retry jump skipped over it


def test_gate_not_asked_for_skipped_steps(tmp_path: Path):
    calls: list[str] = []

    def waiter(run_id, step):
        calls.append(step.name)
        return "approve"

    pipeline = ROUTING_PIPELINE.replace(
        'name = "bugstep"', 'name = "bugstep"\ngate = true')
    d, result = _run(tmp_path, "feature", name="gate", waiter=waiter, pipeline=pipeline)
    assert result.outcome == "DONE"
    assert calls == []  # bugfix-gated step skipped for a feature: no gate asked


# -- submit parity (service + MCP) ---------------------------------------------------

def _wait_done(store: RunStore, run_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = store.get_run(run_id)
        if row and row["outcome"] not in ("RUNNING", "QUEUED"):
            return row
        time.sleep(0.15)
    raise AssertionError(f"run {run_id} never finished")


def test_service_task_kind_validation_and_routing(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    d = _repo(tmp_path, name="svc")
    # project pipeline must be discoverable: move pipe -> .devswarm/pipeline.toml
    (d / ".devswarm").mkdir(exist_ok=True)
    (d / "pipe.toml").rename(d / ".devswarm" / "pipeline.toml")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "pipeline"], cwd=d, check=True)

    store = RunStore(tmp_path / "db.sqlite")
    app = create_app(tmp_path / "db.sqlite")
    client = TestClient(app, raise_server_exceptions=False)
    try:
        bad = client.post("/runs", json={"task": "x", "workspace_dir": str(d),
                                         "task_kind": "bogus"})
        assert bad.status_code == 422
        # no override: heuristic classifies "fix crash" -> bugfix routing
        resp = client.post("/runs", json={"task": "fix crash in parser",
                                          "workspace_dir": str(d)})
        assert resp.status_code == 202
        row = _wait_done(store, resp.json()["run_id"])
        assert row["outcome"] == "DONE"
        assert (d / "bug_ran.txt").exists() and not (d / "feat_ran.txt").exists()
    finally:
        app.state.executor.shutdown()


def test_mcp_plane_task_kind(tmp_path: Path):
    from dev_swarm.executor import Executor
    from dev_swarm.mcp_server import ControlPlane

    d = _repo(tmp_path, name="mcp")
    (d / ".devswarm").mkdir(exist_ok=True)
    (d / "pipe.toml").rename(d / ".devswarm" / "pipeline.toml")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "pipeline"], cwd=d, check=True)

    store = RunStore(tmp_path / "mcp.db")
    plane = ControlPlane(store, Executor(store), [str(tmp_path)])
    try:
        with pytest.raises(ValueError):
            plane.run_submit("x", str(d), task_kind="bogus")
        run_id = plane.run_submit("add a shiny thing", str(d), task_kind="feature")["run_id"]
        assert _wait_done(store, run_id)["outcome"] == "DONE"
        assert (d / "feat_ran.txt").exists() and not (d / "bug_ran.txt").exists()
        # retry keeps the override even though planner heuristic would differ
        retry_id = plane.run_retry(run_id)["run_id"]
        assert _wait_done(store, retry_id)["outcome"] == "DONE"
    finally:
        plane.executor.shutdown()
