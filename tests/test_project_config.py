"""Project-local config: discovery, precedence, init, per-step model (P+)."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from dev_swarm.agents.base import resolve_model
from dev_swarm.cli import main as cli_main
from dev_swarm.config import PROJECT_FILENAME, load_pipeline, resolve_pipeline
from dev_swarm.models import RunConfig
from dev_swarm.orchestrator import run_pipeline
from dev_swarm.service import create_app

MIN_PROJECT = """
[[agents]]
name = "doer"
role = "tester"

[[steps]]
name = "{step}"
uses = "agent.doer"
argv = ["true"]

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
"""


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d



def test_project_file_drives_run(git_repo: Path):
    (git_repo / PROJECT_FILENAME).write_text(MIN_PROJECT.format(step="from-project"))
    pipeline, source = resolve_pipeline(None, str(git_repo))
    res = run_pipeline("t", str(git_repo), RunConfig(), pipeline, run_id="proj1",
                       pipeline_source=source)
    assert res.outcome == "DONE", res.error
    assert res.phase_history == ["test", "done"]
    assert res.pipeline_source.startswith("project:")
    assert "devswarm.toml" in res.pipeline_source


def test_explicit_flag_beats_project_file(git_repo: Path, tmp_path: Path):
    (git_repo / PROJECT_FILENAME).write_text(MIN_PROJECT.format(step="from-project"))
    explicit = tmp_path / "exp.toml"
    explicit.write_text(MIN_PROJECT.format(step="from-explicit"))
    pipeline, source = resolve_pipeline(str(explicit), str(git_repo))
    assert source.startswith("explicit:")
    res = run_pipeline("t", str(git_repo), RunConfig(), pipeline, run_id="proj2",
                       pipeline_source=source)
    assert res.outcome == "DONE", res.error
    assert res.pipeline_source.startswith("explicit:")


def test_broken_project_file_fails_fast(git_repo: Path):
    (git_repo / PROJECT_FILENAME).write_text("[[agents]\nbroken = = =")
    with pytest.raises(ValueError, match="devswarm.toml"):
        resolve_pipeline(None, str(git_repo))


def test_service_rejects_broken_project_file(git_repo: Path, tmp_path: Path):
    (git_repo / PROJECT_FILENAME).write_text("not = [valid")
    client = TestClient(create_app(tmp_path / "p.db"))
    r = client.post("/runs", json={"task": "t", "workspace_dir": str(git_repo)})
    assert r.status_code == 422, r.text
    assert "devswarm.toml" in r.text


def test_per_submit_isolation_across_projects(tmp_path: Path):
    from fastapi.testclient import TestClient

    repos = []
    for name, step in (("a", "step-a"), ("b", "step-b")):
        d = tmp_path / name
        d.mkdir()
        subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
        (d / PROJECT_FILENAME).write_text(MIN_PROJECT.format(step=step))
        repos.append(d)
    client = TestClient(create_app(tmp_path / "iso.db"))
    ida = client.post("/runs", json={"task": "ta", "workspace_dir": str(repos[0])}).json()["run_id"]
    idb = client.post("/runs", json={"task": "tb", "workspace_dir": str(repos[1])}).json()["run_id"]

    def wait_done(rid: str) -> dict:
        deadline = time.time() + 60
        while time.time() < deadline:
            rec = client.get(f"/runs/{rid}").json()
            if rec["outcome"] not in ("RUNNING", "QUEUED"):
                return rec
            time.sleep(0.3)
        raise AssertionError(f"run {rid} still RUNNING")

    ra, rb = wait_done(ida), wait_done(idb)
    assert ra["outcome"] == "DONE" and rb["outcome"] == "DONE", (ra, rb)
    assert ra["pipeline_source"] != rb["pipeline_source"]
    assert ra["pipeline_source"].startswith("project:") and str(repos[0]) in ra["pipeline_source"]
    assert rb["pipeline_source"].startswith("project:") and str(repos[1]) in rb["pipeline_source"]


def test_step_model_beats_agent_beats_run():
    run_cfg = SimpleNamespace(model="run-model")
    agent = SimpleNamespace(model="agent-model")
    assert resolve_model(SimpleNamespace(step=SimpleNamespace(model="step-model"),
                                         agent_def=agent, config=run_cfg)) == "step-model"
    assert resolve_model(SimpleNamespace(step=SimpleNamespace(model=None),
                                         agent_def=agent, config=run_cfg)) == "agent-model"
    assert resolve_model(SimpleNamespace(step=None, agent_def=agent, config=run_cfg)) == "agent-model"
    assert resolve_model(SimpleNamespace(step=None, agent_def=None, config=run_cfg)) == "run-model"
    assert resolve_model(SimpleNamespace(step=None, agent_def=None,
                                         config=SimpleNamespace(model=None))) is None


def test_init_scaffolds_validates_and_protects(git_repo: Path):
    dest = git_repo / ".devswarm"
    assert cli_main(["init", "--dir", str(git_repo)]) == 0
    assert (dest / "pipeline.toml").is_file()
    # minimal by default: no prompt files, no example skill
    assert sorted(p.name for p in dest.rglob("*") if p.is_file()) == ["pipeline.toml"]
    cfg = load_pipeline(dest)  # scaffold passes validation
    assert len(cfg.steps) == 5
    assert len(cfg.agents) == 5  # implicit default agents synthesized by role
    assert cli_main(["init", "--dir", str(git_repo)]) == 1  # refuse overwrite
    assert cli_main(["init", "--dir", str(git_repo), "--force"]) == 0
    assert cli_main(["init", "--dir", "/nope/missing"]) == 2


def test_pipeline_source_visible_via_api(git_repo: Path, tmp_path: Path):
    (git_repo / PROJECT_FILENAME).write_text(MIN_PROJECT.format(step="via-api"))
    client = TestClient(create_app(tmp_path / "src.db"))
    run_id = client.post("/runs", json={"task": "t", "workspace_dir": str(git_repo)}).json()["run_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        rec = client.get(f"/runs/{run_id}").json()
        if rec["outcome"] not in ("RUNNING", "QUEUED"):
            break
        time.sleep(0.3)
    assert rec["outcome"] == "DONE", rec
    assert rec["pipeline_source"].startswith("project:")
    assert "step-a" not in str(rec)  # sanity: no cross-talk from other tests
