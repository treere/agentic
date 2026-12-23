"""Run history: step metadata, history/export/stats/prune."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from dev_swarm import observability
from dev_swarm.cli import main as cli_main
from dev_swarm.config import load_pipeline
from dev_swarm.models import Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_orchestration
from dev_swarm.store import RunStore

MIN_PLAN = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def write_cfg(tmp_path: Path, body: str, name: str = "p.toml") -> str:
    p = tmp_path / name
    p.write_text(body)
    return str(p)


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


def test_step_events_carry_model_and_duration(git_repo: Path, tmp_path: Path):
    seen: list[tuple] = []

    def sink(run_id, kind, payload):
        seen.append((kind, payload))

    observability.add_event_sink(sink)
    try:
        roles = Roles(plan=lambda ctx: Plan(summary="s"))
        res = run_orchestration("t", str(git_repo), RunConfig(model="test-model"),
                                roles=roles, pipeline=load_pipeline(write_cfg(tmp_path, MIN_PLAN)))
    finally:
        observability._event_sinks.remove(sink)
    assert res.outcome == "DONE"
    steps = [p for k, p in seen if k == "step"]
    assert steps, "no step events emitted"
    assert steps[0]["model"] == "test-model"
    assert isinstance(steps[0]["duration_ms"], int) and steps[0]["duration_ms"] >= 0


def test_step_event_falls_back_to_heuristic(git_repo: Path, tmp_path: Path):
    seen: list[tuple] = []

    def sink(run_id, kind, payload):
        seen.append((kind, payload))

    observability.add_event_sink(sink)
    try:
        roles = Roles(plan=lambda ctx: Plan(summary="s"))
        run_orchestration("t", str(git_repo), RunConfig(),
                          roles=roles, pipeline=load_pipeline(write_cfg(tmp_path, MIN_PLAN)))
    finally:
        observability._event_sinks.remove(sink)
    models = [p.get("model") for k, p in seen if k == "step"]
    assert models and all(m == "heuristic" for m in models)


def seed_store(tmp_path: Path) -> str:
    db = tmp_path / "h.db"
    st = RunStore(db)
    st.create_run("r1", "fix login", "/r/one")
    st.update_run("r1", {"outcome": "DONE", "phase": "done", "iterations": 2,
                         "created_at": "2026-01-01T00:00:00+00:00",
                         "finished_at": "2026-01-01T01:00:00+00:00"})
    st.append_event("r1", "step", {"step": "test", "ok": False, "model": "m"})
    st.append_event("r1", "phase", {"phase": "done"})
    st.create_run("r2", "add docs", "/r/two")
    st.update_run("r2", {"outcome": "FAILED", "phase": "failed", "iterations": 3,
                         "created_at": "2026-02-01T00:00:00+00:00",
                         "finished_at": "2026-02-01T00:30:00+00:00"})
    st.append_event("r2", "step", {"step": "lint", "ok": False})
    return str(db)


def test_history_filters(tmp_path: Path, capsys):
    db = seed_store(tmp_path)
    assert cli_main(["history", "--db", db]) == 0
    out = capsys.readouterr().out
    assert "r1" in out and "r2" in out
    assert cli_main(["history", "--db", db, "--outcome", "DONE"]) == 0
    out = capsys.readouterr().out
    assert "r1" in out and "r2" not in out
    assert cli_main(["history", "--db", db, "--workspace", "/r/two"]) == 0
    out = capsys.readouterr().out
    assert "r2" in out and "r1" not in out
    assert cli_main(["history", "--db", db, "--task", "login"]) == 0
    out = capsys.readouterr().out
    assert "r1" in out and "r2" not in out
    assert cli_main(["history", "--db", db, "--since", "2026-01-15"]) == 0
    out = capsys.readouterr().out
    assert "r2" in out and "r1" not in out
    assert cli_main(["history", "--db", db, "nope"]) == 1


def test_history_single_run_timeline(tmp_path: Path, capsys):
    db = seed_store(tmp_path)
    assert cli_main(["history", "--db", db, "r1"]) == 0
    out = capsys.readouterr().out
    assert "DONE" in out and "fix login" in out and "test" in out


def test_export_json_and_markdown(tmp_path: Path, capsys):
    db = seed_store(tmp_path)
    out_json = tmp_path / "r1.json"
    assert cli_main(["export", "--db", db, "r1", "--out", str(out_json)]) == 0
    bundle = json.loads(out_json.read_text())
    assert bundle["run"]["run_id"] == "r1"
    assert any(e["kind"] == "step" for e in bundle["events"])
    assert cli_main(["export", "--db", db, "r1", "--format", "markdown"]) == 0
    md = capsys.readouterr().out
    assert "# Run r1 — DONE" in md and "## Timeline" in md and "## Verdicts" in md
    assert cli_main(["export", "--db", db, "nope"]) == 1


def test_stats_math(tmp_path: Path, capsys):
    db = seed_store(tmp_path)
    assert cli_main(["stats", "--db", db]) == 0
    out = capsys.readouterr().out
    assert "DONE=1" in out and "FAILED=1" in out
    assert "success rate: 50%" in out
    assert "avg iterations: 2.5" in out
    assert "test" in out  # top failing steps
    assert "/r/one" in out and "/r/two" in out


def test_stats_empty(tmp_path: Path, capsys):
    assert cli_main(["stats", "--db", str(tmp_path / "empty.db")]) == 0
    assert "no runs match" in capsys.readouterr().out


def test_prune_preview_execute_and_refuse(tmp_path: Path, capsys):
    db = seed_store(tmp_path)
    assert cli_main(["prune", "--db", db]) == 2  # refuses unbounded
    assert cli_main(["prune", "--db", db, "--older-than", "30d"]) == 0
    out = capsys.readouterr().out
    assert "would delete" in out and "re-run with --yes" in out
    assert "r1" in [r["run_id"] for r in RunStore(db).list_runs()]  # nothing deleted
    # make r2 young so only r1 is pruned
    RunStore(db).update_run("r2", {"created_at": "2026-12-01T00:00:00+00:00",
                                   "finished_at": "2026-12-01T00:30:00+00:00"})
    import re
    from datetime import datetime, timezone

    # freeze "now" by using a huge window that only matches r1 (Jan 2026)
    assert cli_main(["prune", "--db", db, "--older-than", "300d", "--yes"]) == 0
    remaining = [r["run_id"] for r in RunStore(db).list_runs()]
    assert "r1" not in remaining and "r2" in remaining
    out = capsys.readouterr().out
    assert re.search(r"deleted 1 runs and 2 events", out)


def test_ui_has_history_hooks(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    client = TestClient(create_app(tmp_path / "ui.db"))
    js = client.get("/app.js").text
    assert "exportBtn" in js and "downloadExport" in js
    assert "stepsBox" in js and "paintSteps" in js
    assert "data-tab" in js


def test_runs_feed_streams_snapshot_and_updates(git_repo: Path, tmp_path: Path):
    import json as _json
    import threading
    import time as _time
    import urllib.request

    import uvicorn
    from fastapi.testclient import TestClient

    from dev_swarm.service import _runs_snapshot, _snapshot_hash, create_app

    app = create_app(tmp_path / "feed.db")
    # snapshot hash tracks store changes (the feed re-emits only on change)
    before = _snapshot_hash(_runs_snapshot(app.state.store))
    client = TestClient(app)
    rid = client.post("/runs", json={"task": "t", "workspace_dir": str(git_repo)}).json()["run_id"]
    assert _snapshot_hash(_runs_snapshot(app.state.store)) != before

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18767, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = _time.time() + 20
    while not server.started and _time.time() < deadline:
        _time.sleep(0.1)
    assert server.started
    try:
        # live stream over real HTTP: first frame arrives immediately
        req = urllib.request.Request("http://127.0.0.1:18767/runs/events",
                                     headers={"Accept": "text/event-stream"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            assert resp.status == 200
            assert "text/event-stream" in resp.headers.get("Content-Type", "")
            body = ""
            for raw in resp:
                body += raw.decode(errors="replace")
                if "\n\n" in body:
                    break
        snap = _json.loads([ln for ln in body.splitlines() if ln.startswith("data:")][0][len("data:"):])
        assert snap["version"] == 1
        assert any(r["run_id"] == rid for r in snap["runs"])
    finally:
        server.should_exit = True
        t.join(timeout=15)
    # let the background run finish so threads don't leak into other tests
    deadline = _time.time() + 60
    while _time.time() < deadline:
        if client.get(f"/runs/{rid}").json()["outcome"] not in ("RUNNING", "QUEUED"):
            break
        _time.sleep(0.5)
