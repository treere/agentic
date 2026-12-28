"""Service + store + UI checks (FastAPI TestClient, real quick runs)."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dev_swarm import store as store_mod
from dev_swarm.cli import main as cli_main
from dev_swarm.service import create_app
from dev_swarm.store import RunStore
from tests.helpers import default_pipeline_with_verify


def make_client(tmp_path: Path, *verify_argv: str, db: str = "test.db") -> TestClient:
    """App with full default flow + TOML-declared verification when argv given."""
    if verify_argv:
        return TestClient(create_app(tmp_path / db,
                                     config_path=default_pipeline_with_verify(tmp_path, *verify_argv)))
    return TestClient(create_app(tmp_path / db))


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


def make_client(tmp_path: Path, *verify_argv: str, db: str = "test.db") -> TestClient:
    """App with TOML-declared verification when argv given, bare default otherwise."""
    if verify_argv:
        return TestClient(create_app(tmp_path / db,
                                     config_path=default_pipeline_with_verify(tmp_path, *verify_argv)))
    return TestClient(create_app(tmp_path / db))


def wait_outcome(client: TestClient, run_id: str, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/runs/{run_id}").json()
        if r["outcome"] not in ("RUNNING", "QUEUED"):
            return r
        time.sleep(0.3)
    raise AssertionError(f"run {run_id} still RUNNING after {timeout}s")


def test_submit_runs_async_and_completes(git_repo: Path, tmp_path: Path):
    client = make_client(tmp_path, "true")
    r = client.post("/runs", json={"task": "svc note", "workspace_dir": str(git_repo)})
    assert r.status_code == 202, r.text
    run_id = r.json()["run_id"]
    first = client.get(f"/runs/{run_id}").json()
    assert first["outcome"] in ("RUNNING", "DONE")  # returned before completion
    final = wait_outcome(client, run_id)
    assert final["outcome"] == "DONE", final
    assert final["integration"]["branch"].startswith("agent/")


def test_submit_rejects_bad_workspace(tmp_path: Path):
    client = make_client(tmp_path)
    r = client.post("/runs", json={"task": "x", "workspace_dir": "/nope/not-here"})
    assert r.status_code == 422
    plain = tmp_path / "plain"
    plain.mkdir()
    r = client.post("/runs", json={"task": "x", "workspace_dir": str(plain)})
    assert r.status_code == 422


def test_submit_queues_on_busy_workspace(git_repo: Path, tmp_path: Path):
    client = make_client(tmp_path, "sleep", "8")
    r1 = client.post("/runs", json={"task": "slow", "workspace_dir": str(git_repo)})
    assert r1.status_code == 202
    run1 = r1.json()["run_id"]
    try:
        r2 = client.post("/runs", json={"task": "other", "workspace_dir": str(git_repo)})
        assert r2.status_code == 202  # queued, not rejected
        queued = client.get(f"/runs/{r2.json()['run_id']}").json()
        assert queued["outcome"] == "QUEUED"
        assert queued["queue_position"] == 1
        # cancel the queued run before it starts
        cancelled = client.delete(f"/runs/{queued['run_id']}")
        assert cancelled.status_code == 202
        assert cancelled.json()["status"] == "cancelled"
    finally:
        wait_outcome(client, run1, timeout=60.0)


def test_unknown_run_404(tmp_path: Path):
    client = make_client(tmp_path)
    assert client.get("/runs/doesnotexist").status_code == 404
    assert client.get("/runs/doesnotexist/events").status_code == 404


def test_sse_replays_and_closes(git_repo: Path, tmp_path: Path):
    client = make_client(tmp_path, "true")
    run_id = client.post("/runs", json={"task": "sse", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_outcome(client, run_id)
    with client.stream("GET", f"/runs/{run_id}/events") as resp:
        assert resp.status_code == 200
        body = resp.read().decode()
    assert '"kind": "phase"' in body  # kind travels inside the data payload
    assert '"kind": "done"' in body
    assert "event: phase" not in body  # unnamed events, no client kind registry


def test_store_tail_cap(tmp_path: Path):
    st = RunStore(tmp_path / "cap.db", max_events_per_run=5)
    st.create_run("r1", "t", "/w")
    for i in range(8):
        st.append_event("r1", "tick", {"n": i})
    evs = st.get_events("r1")
    assert len(evs) == 5
    assert store_mod.json.loads(evs[-1]["payload"])["n"] == 7
    row = st.get_run("r1")
    assert row and row["truncated"] == 1


def test_runs_list_newest_first(git_repo: Path, tmp_path: Path):
    client = make_client(tmp_path, "true")
    first = client.post("/runs", json={"task": "t0", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_outcome(client, first)
    second = client.post("/runs", json={"task": "t1", "workspace_dir": str(git_repo)}).json()["run_id"]
    wait_outcome(client, second)
    listed = [r["run_id"] for r in client.get("/runs").json()]
    assert listed[0] == second and listed[1] == first


def test_ui_serves_dashboard(tmp_path: Path):
    client = make_client(tmp_path)
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "/app.js" in r.text and "/styles.css" in r.text and "EventSource" not in r.text
    css = client.get("/styles.css")
    assert css.status_code == 200 and "text/css" in css.headers["content-type"]
    assert "--bg" in css.text and ".stepper" in css.text
    js = client.get("/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert "EventSource" in js.text and "stepper" in js.text
    assert "fmtMs" in js.text and 'd.step || d.step_kind' in js.text  # step name first, human durations
    assert "task-cell" in js.text and "pre-wrap" in css.text  # multiline tasks stay readable
    assert js.headers.get("cache-control") == "no-cache"  # updated UI never ships stale from cache


def test_cli_submit_and_watch_e2e(git_repo: Path, tmp_path: Path):
    import uvicorn

    app = create_app(tmp_path / "e2e.db", config_path=default_pipeline_with_verify(tmp_path, "true"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18765, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.1)
    assert server.started
    try:
        assert cli_main(["submit", "--task", "e2e note", "--dir", str(git_repo),
                         "--server", "http://127.0.0.1:18765"]) == 0
        import json as _json
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:18765/runs", timeout=10) as resp:
            run_id = _json.load(resp)[0]["run_id"]
        assert cli_main(["watch", run_id, "--server", "http://127.0.0.1:18765"]) == 0
    finally:
        server.should_exit = True
        t.join(timeout=15)


def test_run_detail_kind_fallback_and_stored_options(git_repo: Path, tmp_path: Path):
    client = make_client(tmp_path, "true")
    run_id = client.post("/runs", json={"task": "fallback check", "workspace_dir": str(git_repo),
                                        "task_kind": "chore"}).json()["run_id"]
    wait_outcome(client, run_id)
    rec = client.get(f"/runs/{run_id}").json()
    assert rec["task_kind"] == "chore"  # stored submit option, exposed for edit prefill
    assert rec["classified_kind"]  # from the classified event (heuristic/override)
    assert rec["model"] is None and rec["skip_approvals"] is False
    assert "assessed_risk" in rec  # present (may be None without a reviewer)
