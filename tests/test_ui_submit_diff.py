"""Submit/retry/diff/allowlist (P1)."""

from __future__ import annotations

import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dev_swarm import tools_git
from dev_swarm.service import create_app
from dev_swarm.store import RunStore
from tests.helpers import default_pipeline_with_verify, verify_pipeline_path


def app_with_verify(tmp_path: Path, db: str, *argv: str, **kwargs) -> TestClient:
    return TestClient(create_app(tmp_path / db,
                                 config_path=default_pipeline_with_verify(tmp_path, *argv),
                                 **kwargs))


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


def wait_outcome(client: TestClient, run_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/runs/{run_id}").json()
        if r["outcome"] not in ("RUNNING", "QUEUED"):
            return r
        time.sleep(0.3)
    raise AssertionError(f"run {run_id} still RUNNING")


def test_allowlist_accept_reject(git_repo: Path, tmp_path: Path):
    from dev_swarm.workspace import Workspace

    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=other, check=True, capture_output=True)
    client = app_with_verify(tmp_path, "a.db", "true", allowed_roots=[str(git_repo)])
    ok = client.post("/runs", json={"task": "in", "workspace_dir": str(git_repo)})
    assert ok.status_code == 202
    wait_outcome(client, ok.json()["run_id"])
    bad = client.post("/runs", json={"task": "out", "workspace_dir": str(other)})
    assert bad.status_code == 422
    assert "allowed roots" in bad.text
    # no roots configured -> current behavior (allowed)
    open_client = app_with_verify(tmp_path, "b.db", "true")
    r = open_client.post("/runs", json={"task": "in", "workspace_dir": str(other)})
    assert r.status_code == 202
    wait_outcome(open_client, r.json()["run_id"])


def test_retry_resubmits_identical_params(git_repo: Path, tmp_path: Path):
    client = app_with_verify(tmp_path, "r.db", "true")
    first = client.post("/runs", json={"task": "retry me", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_outcome(client, first)
    second = client.post(f"/runs/{first}/retry").json()["run_id"]
    assert second != first
    final = wait_outcome(client, second)
    assert final["outcome"] == "DONE"
    assert final["task"] == "retry me"


def test_retry_unknown_and_missing_params(tmp_path: Path):
    client = TestClient(create_app(tmp_path / "r2.db"))
    assert client.post("/runs/nope/retry").status_code == 404
    app = client  # store reachable via app state
    store: RunStore = app.app.state.store
    store.create_run("legacy", "old", "/tmp")
    r = client.post("/runs/legacy/retry")
    assert r.status_code == 422


def test_retry_busy_workspace_queues(git_repo: Path, tmp_path: Path):
    client = app_with_verify(tmp_path, "r3.db", "sleep", "6")
    done = client.post("/runs", json={"task": "quick", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_outcome(client, done)
    slow = client.post("/runs", json={"task": "slow", "workspace_dir": str(git_repo)}).json()["run_id"]
    try:
        retry = client.post(f"/runs/{done}/retry")
        assert retry.status_code == 202  # queued behind the slow run, not rejected
        retry_id = retry.json()["run_id"]
        assert retry_id != done
        assert wait_outcome(client, retry_id, timeout=60.0)["outcome"] == "DONE"
    finally:
        wait_outcome(client, slow, timeout=60.0)


def test_diff_endpoint(git_repo: Path, tmp_path: Path):
    client = app_with_verify(tmp_path, "d.db", "true")
    run_id = client.post("/runs", json={"task": "diff me", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_outcome(client, run_id)
    r = client.get(f"/runs/{run_id}/diff")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["files"] and body["branch"].startswith("agent/")
    assert "AGENT_RUN.md" in body["diff"]
    assert client.get("/runs/nope/diff").status_code == 404
    # run without a branch -> 409
    store: RunStore = client.app.state.store
    store.create_run("nobranch", "t", str(git_repo))
    assert client.get("/runs/nobranch/diff").status_code == 409


def test_branch_diff_truncation(git_repo: Path):
    from dev_swarm.workspace import Workspace

    ws = Workspace(git_repo)
    tools_git.create_branch(ws, "agent/big")
    (git_repo / "big.txt").write_text("x\n" * 5000)
    tools_git.commit_all(ws, "big")
    full = tools_git.branch_diff(ws, "agent/big")
    assert full["files"] and not full["truncated"]
    small = tools_git.branch_diff(ws, "agent/big", cap=50)
    assert small["truncated"] and len(small["diff"]) == 50


def test_migrate_old_db(tmp_path: Path):
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute("""CREATE TABLE runs(run_id TEXT PRIMARY KEY, task TEXT NOT NULL,
            workspace_dir TEXT NOT NULL, outcome TEXT NOT NULL DEFAULT 'RUNNING',
            phase TEXT NOT NULL DEFAULT 'plan', iterations INTEGER NOT NULL DEFAULT 0,
            phase_history TEXT NOT NULL DEFAULT '[]', plan TEXT, test_report TEXT,
            review TEXT, integration TEXT, error TEXT NOT NULL DEFAULT '',
            truncated INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL, finished_at TEXT)""")
        conn.execute("INSERT INTO runs(run_id, task, workspace_dir, created_at) VALUES('o','t','/w','now')")
    st = RunStore(db)
    assert st.get_request("o") is None
    st.save_request("o", {"task": "t"})
    assert st.get_request("o") == {"task": "t"}


def test_ui_has_submit_retry_diff_hooks(tmp_path: Path):
    client = TestClient(create_app(tmp_path / "u.db"))
    html = client.get("/").text
    assert 'id="submitForm"' in html and 'id="submitModal"' in html and 'id="toasts"' in html
    js = client.get("/app.js").text
    assert "Retry with same parameters" in js and "Cancel run" in js
    assert 'data-tab' in js and "showDiff" not in js  # diff is a tab now
    assert "stepper" in js and "EventSource" in js
