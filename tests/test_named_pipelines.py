"""Named pipeline files: resolution, precedence, submit parity, dashboard picker."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from dev_swarm.config import list_named_pipelines, load_pipeline, resolve_pipeline
from dev_swarm.executor import Executor
from dev_swarm.mcp_server import ControlPlane
from dev_swarm.models import RunConfig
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
    (d / ".devswarm" / "pipelines").mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    (d / ".devswarm" / "pipelines" / "bugfix.toml").write_text(PLAN_ONLY)
    (d / ".devswarm" / "pipelines" / "review-only.toml").write_text(PLAN_ONLY)
    (d / "rootpipe.pipeline.toml").write_text(PLAN_ONLY)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _wait_done(store: RunStore, run_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = store.get_run(run_id)
        if row and row["outcome"] not in ("RUNNING", "QUEUED"):
            return row
        time.sleep(0.15)
    raise AssertionError(f"run {run_id} never finished")


def test_resolver_canonical_fallback_and_listing(tmp_path: Path):
    repo = _repo(tmp_path)
    cfg, source = resolve_pipeline(None, str(repo), pipeline_name="bugfix")
    assert source.startswith("named:") and source.endswith("bugfix.toml")
    assert [s.name for s in cfg.steps] == ["plan"]

    cfg2, source2 = resolve_pipeline(None, str(repo), pipeline_name="rootpipe")
    assert source2.endswith("rootpipe.pipeline.toml")

    assert list_named_pipelines(repo) == ["bugfix", "review-only", "rootpipe"]


def test_resolver_unknown_traversal_and_precedence(tmp_path: Path):
    repo = _repo(tmp_path)
    with pytest.raises(ValueError, match="unknown pipeline"):
        resolve_pipeline(None, str(repo), pipeline_name="nope")
    with pytest.raises(ValueError, match="invalid pipeline name"):
        resolve_pipeline(None, str(repo), pipeline_name="../secret")
    # explicit config wins over named pipeline
    explicit = tmp_path / "explicit.toml"
    explicit.write_text(PLAN_ONLY.replace('name = "plan"', 'name = "explicit-plan"'))
    cfg, source = resolve_pipeline(explicit, str(repo), pipeline_name="bugfix")
    assert source.startswith("explicit:")
    assert cfg.steps[0].name == "explicit-plan"


def test_executor_submit_by_name_and_retry(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    ex = Executor(store)
    try:
        run_id = ex.submit("t", str(repo), RunConfig(pipeline_name="bugfix"),
                           request={"task": "t", "workspace_dir": str(repo),
                                    "pipeline_name": "bugfix"})
        row = _wait_done(store, run_id)
        assert row["outcome"] == "DONE"
        assert row["pipeline_source"].startswith("named:")
        retry_id = ex.resubmit(run_id)
        row2 = _wait_done(store, retry_id)
        assert row2["outcome"] == "DONE"
        assert row2["pipeline_source"].startswith("named:")
    finally:
        ex.shutdown()


def test_service_named_submit_and_projects_listing(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "svc.db")
    app = create_app(tmp_path / "svc.db", allowed_roots=[str(tmp_path)])
    client = TestClient(app, raise_server_exceptions=False)
    try:
        bad = client.post("/runs", json={"task": "t", "workspace_dir": str(repo),
                                         "pipeline_name": "bad/name"})
        assert bad.status_code == 422
        resp = client.post("/runs", json={"task": "t", "workspace_dir": str(repo),
                                          "pipeline_name": "review-only"})
        assert resp.status_code == 202
        row = _wait_done(store, resp.json()["run_id"])
        assert row["outcome"] == "DONE"
        assert row["pipeline_source"].startswith("named:")
        projects = client.get("/projects").json()
        mine = [p for p in projects if p["path"] == str(repo.resolve())]
        assert mine and mine[0]["pipelines"] == ["bugfix", "review-only", "rootpipe"]
    finally:
        app.state.executor.shutdown()


def test_mcp_plane_named_submit(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "mcp.db")
    plane = ControlPlane(store, Executor(store), [str(tmp_path)])
    try:
        with pytest.raises(ValueError):
            plane.run_submit("t", str(repo), pipeline_name="bad/name")
        run_id = plane.run_submit("t", str(repo), pipeline_name="bugfix")["run_id"]
        row = _wait_done(store, run_id)
        assert row["outcome"] == "DONE"
        assert row["pipeline_source"].startswith("named:")
    finally:
        plane.executor.shutdown()


def test_ui_picker_and_cli_flag():
    from dev_swarm.cli import build_parser

    args = build_parser().parse_args(["run", "--task", "t", "--dir", "d", "--pipeline", "bugfix"])
    assert args.pipeline_name == "bugfix"
    args2 = build_parser().parse_args(["submit", "--task", "t", "--dir", "d", "--pipeline", "rev"])
    assert args2.pipeline_name == "rev"

    ui_dir = Path("dev_swarm/ui")
    index = (ui_dir / "index.html").read_text()
    app_js = (ui_dir / "app.js").read_text()
    assert 'id="fPipeline"' in index and 'id="fPipelineText"' in index
    assert "populatePipelines" in app_js and "pipeline_name" in app_js
