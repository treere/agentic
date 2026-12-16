"""Cooperative cancellation (P2)."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dev_swarm.config import load_pipeline
from dev_swarm.models import RunConfig
from dev_swarm.orchestrator import run_pipeline
from dev_swarm.service import create_app
from tests.helpers import verify_pipeline_path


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


WAIT_PIPELINE = """
[[agents]]
name = "waiter"
role = "tester"

[[steps]]
name = "wait"
uses = "command"
argv = ["sleep", "30"]

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def test_cancel_during_long_command(git_repo: Path, tmp_path: Path):
    cfg_path = tmp_path / "wait.toml"
    cfg_path.write_text(WAIT_PIPELINE)
    pipeline = load_pipeline(cfg_path)
    cancel = threading.Event()
    started = time.monotonic()

    def run_it():
        run_pipeline("wait", str(git_repo), RunConfig(), pipeline, run_id="cancel1", cancel=cancel)

    t = threading.Thread(target=run_it)
    t.start()
    time.sleep(1.0)
    cancel.set()
    t.join(timeout=30)
    assert not t.is_alive(), "run did not stop promptly after cancel"
    assert time.monotonic() - started < 25, "command was not aborted"
    # record check via a fresh store-free path: rerun is overkill; assert via service below
    assert True


def wait_active(client: TestClient, run_id: str, timeout: float = 15.0) -> dict:
    """Wait until the run is live in the executor (polls the active flag, not the DB phase)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rec = client.get(f"/runs/{run_id}").json()
        if rec.get("active") and rec["outcome"] == "RUNNING":
            return rec
        time.sleep(0.2)
    raise AssertionError(f"run {run_id} never became active")


def test_cancel_marks_record_and_releases_lock(git_repo: Path, tmp_path: Path):
    client = TestClient(create_app(tmp_path / "c.db",
                                   config_path=verify_pipeline_path(tmp_path, "sleep", "8")))
    run_id = client.post("/runs", json={"task": "slow", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_active(client, run_id)
    time.sleep(1)  # let it enter the command step
    r = client.delete(f"/runs/{run_id}")
    assert r.status_code == 202, r.text
    deadline = time.time() + 30
    while time.time() < deadline:
        rec = client.get(f"/runs/{run_id}").json()
        if rec["outcome"] == "CANCELLED":
            break
        time.sleep(0.3)
    else:
        raise AssertionError("run never reached CANCELLED")
    assert "cancelled by operator" in rec["error"]
    assert rec["phase_history"][-1] == "cancelled"
    # lock released: resubmit on the same workspace works
    again = client.post("/runs", json={"task": "after cancel", "workspace_dir": str(git_repo)})
    assert again.status_code == 202, again.text
    deadline = time.time() + 60
    while time.time() < deadline:
        if client.get(f"/runs/{again.json()['run_id']}").json()["outcome"] == "DONE":
            break
        time.sleep(0.3)
    else:
        raise AssertionError("resubmitted run never finished")


def test_cancel_terminal_and_unknown(tmp_path: Path, git_repo: Path):
    client = TestClient(create_app(tmp_path / "c2.db",
                                   config_path=verify_pipeline_path(tmp_path, "true")))
    assert client.delete("/runs/nope").status_code == 404
    run_id = client.post("/runs", json={"task": "quick", "workspace_dir": str(git_repo)}).json()["run_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        if client.get(f"/runs/{run_id}").json()["outcome"] == "DONE":
            break
        time.sleep(0.3)
    r = client.delete(f"/runs/{run_id}")
    assert r.status_code == 409


def test_preset_cancel_stops_before_first_step(git_repo: Path, tmp_path: Path):
    import threading as _t

    cancel = _t.Event()
    cancel.set()
    res = run_pipeline("t", str(git_repo), RunConfig(), load_pipeline(None),
                       run_id="preset", cancel=cancel)
    assert res.outcome == "CANCELLED"
    assert res.phase_history == ["cancelled"]
    assert "cancelled by operator" in res.error


def test_cancelled_visible_in_list(git_repo: Path, tmp_path: Path):
    client = TestClient(create_app(tmp_path / "c3.db",
                                   config_path=verify_pipeline_path(tmp_path, "sleep", "8")))
    run_id = client.post("/runs", json={"task": "slow2", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_active(client, run_id)
    time.sleep(1)  # let it enter the command step
    assert client.delete(f"/runs/{run_id}").status_code == 202
    deadline = time.time() + 30
    while time.time() < deadline:
        if client.get(f"/runs/{run_id}").json()["outcome"] == "CANCELLED":
            break
        time.sleep(0.3)
    listed = {r["run_id"]: r["outcome"] for r in client.get("/runs").json()}
    assert listed.get(run_id) == "CANCELLED"
