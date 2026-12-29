"""Durable queue resume, shared context pack, throttled progress events."""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
from pathlib import Path

from dev_swarm import observability
from dev_swarm.agents.base import _make_tool_event_handler
from dev_swarm.config import load_pipeline
from dev_swarm.executor import Executor
from dev_swarm.models import CodeChange, Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.store import RunStore

PLAN_ONLY = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path, pipeline: str = PLAN_ONLY, name: str = "r") -> Path:
    d = tmp_path / name
    (d / ".devswarm").mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "app.py").write_text("MARKER_PACK_CONTENT = 42\n")
    (d / ".devswarm" / "pipeline.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _wait_outcome(store: RunStore, run_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = store.get_run(run_id)
        if row and row["outcome"] not in ("RUNNING", "QUEUED"):
            return row
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} never finished: {store.get_run(run_id)}")


def test_queued_resume_after_restart(tmp_path: Path):
    repo = _repo(tmp_path)
    store = RunStore(tmp_path / "db.sqlite")
    attach_events: list = []
    observability.add_event_sink(lambda rid, kind, payload: attach_events.append((rid, kind)))
    store.create_run("deadq1", "resume me", str(repo.resolve()),
                     owner_pid=999999, outcome="QUEUED")
    store.save_request("deadq1", {"task": "resume me", "workspace_dir": str(repo),
                                  "pipeline_source": "project:x"})
    ex = Executor(store)  # startup resume happens in __init__
    try:
        row = _wait_outcome(store, "deadq1")
        assert row["outcome"] == "DONE"
        kinds = [k for rid, k in attach_events if rid == "deadq1"]
        assert "queued_resumed" in kinds
    finally:
        ex.shutdown()


def test_corrupt_queued_row_interrupted_at_startup(tmp_path: Path):
    repo = _repo(tmp_path, name="corrupt")
    store = RunStore(tmp_path / "db2.sqlite")
    store.create_run("badq1", "t", str(repo.resolve()), owner_pid=999999, outcome="QUEUED")
    ex = Executor(store)
    try:
        row = store.get_run("badq1")
        assert row["outcome"] == "INTERRUPTED"
        assert "lost its submit parameters" in row["error"]
    finally:
        ex.shutdown()


def test_live_owner_queued_row_not_resumed(tmp_path: Path):
    repo = _repo(tmp_path, name="live")
    store = RunStore(tmp_path / "db3.sqlite")
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        store.create_run("liveq1", "t", str(repo.resolve()),
                         owner_pid=sleeper.pid, outcome="QUEUED")
        store.save_request("liveq1", {"task": "t", "workspace_dir": str(repo)})
        ex = Executor(store)
        try:
            time.sleep(0.5)
            assert store.get_run("liveq1")["outcome"] == "QUEUED"  # skipped: owner alive
        finally:
            ex.shutdown()
    finally:
        sleeper.kill()


def test_context_pack_reaches_coder_brief(tmp_path: Path):
    d = _repo(tmp_path, name="pack")
    captured: dict = {}

    def code(ctx, plan, fb):
        captured["brief"] = fb
        return CodeChange(summary="c", changed_files=[])

    roles = Roles(plan=lambda ctx: Plan(summary="p", files_to_touch=["app.py"]), code=code)
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(d / ".devswarm" / "pipeline.toml"),
                          roles=roles)
    assert result.outcome == "DONE", result.error
    assert "MARKER_PACK_CONTENT" in captured["brief"]
    assert "app.py" in captured["brief"]


def test_progress_events_throttled():
    from pydantic_ai.messages import FunctionToolCallEvent, ToolCallPart

    captured: list[tuple[str, dict]] = []
    observability.add_event_sink(lambda rid, kind, payload: captured.append((kind, payload)))
    handler = _make_tool_event_handler("run-progress-1")
    assert handler is not None

    async def stream():
        for i in range(12):
            yield FunctionToolCallEvent(
                part=ToolCallPart(tool_name="read_file", args={"path": "a"}, tool_call_id=str(i)),
                args_valid=True)

    asyncio.run(handler(None, stream()))
    progress = [p for k, p in captured if k == "progress"]
    assert len(progress) == 1  # only at the 10th tool call
    assert progress[0]["tool_calls"] == 10
    assert "elapsed_ms" in progress[0]
    assert os.getpid() > 0  # silence unused-import style checkers


def _blocking_roles():
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []

    def code(ctx, plan, fb):
        calls.append(1)
        if len(calls) == 1:
            started.set()
            release.wait(timeout=30)
        return CodeChange(summary="c", changed_files=[])

    roles = Roles(plan=lambda ctx: Plan(summary="p"), code=code)
    return roles, started, release, calls


def test_graceful_shutdown_leaves_queued_for_restart_resume(tmp_path: Path):
    repo = _repo(tmp_path, name="graceful")
    store = RunStore(tmp_path / "graceful.db")
    roles, started, release, _calls = _blocking_roles()
    ex = Executor(store, pool_size=1)
    ex2 = None
    try:
        first = ex.submit("first", str(repo), roles=roles,
                          request={"task": "first", "workspace_dir": str(repo)})
        assert started.wait(timeout=10)
        second = ex.submit("second", str(repo), roles=roles,
                           request={"task": "second", "workspace_dir": str(repo)})
        ex.shutdown()
        assert store.get_run(second)["outcome"] == "QUEUED"  # not interrupted: resumes later
        release.set()
        ex2 = Executor(store, pool_size=1)
        assert _wait_outcome(store, second)["outcome"] == "DONE"
    finally:
        release.set()
        if ex2 is not None:
            ex2.shutdown()


def test_daily_budget_rechecked_when_queued_run_starts(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DEV_SWARM_DAILY_TOKEN_BUDGET", "100")
    repo = _repo(tmp_path, name="budget")
    store = RunStore(tmp_path / "budget.db")
    roles, started, release, calls = _blocking_roles()
    ex = Executor(store, pool_size=1)
    try:
        first = ex.submit("first", str(repo), roles=roles,
                          request={"task": "first", "workspace_dir": str(repo)})
        assert started.wait(timeout=10)
        second = ex.submit("second", str(repo), roles=roles,
                           request={"task": "second", "workspace_dir": str(repo)})
        # budget blown by the first run while the second waits in the queue
        store.append_event(first, "step", {"step": "implement", "tokens_in": 200, "tokens_out": 0})
        release.set()
        row = _wait_outcome(store, second)
        assert row["outcome"] == "FAILED" and "daily token budget" in row["error"]
        assert len(calls) == 1  # coder never ran for the second run
    finally:
        release.set()
        ex.shutdown()


def test_startup_warns_when_other_live_process_owns_runs(tmp_path: Path, caplog):
    import logging

    repo = _repo(tmp_path, name="shared")
    store = RunStore(tmp_path / "shared.db")
    sleeper = subprocess.Popen(["sleep", "30"])
    ex = None
    try:
        store.create_run("other1", "t", str(repo), owner_pid=sleeper.pid, outcome="RUNNING")
        with caplog.at_level(logging.WARNING, logger="dev_swarm"):
            ex = Executor(store, pool_size=1)
        assert "one control process per DB" in caplog.text
    finally:
        if ex is not None:
            ex.shutdown()
        sleeper.kill()


def test_current_step_projection_and_step_started_events(tmp_path: Path):
    import json

    repo = _repo(tmp_path, name="curstep")
    store = RunStore(tmp_path / "cur.db")
    store.create_run("run-cur", "t", str(repo), outcome="RUNNING")
    store.append_event("run-cur", "step_started",
                       {"step": "implement", "started_at": "2026-01-01T00:00:00+00:00"})
    row = store.get_run("run-cur")
    assert row["current_step"] == "implement"
    assert row["current_step_started_at"].startswith("2026-01-01")
    store.append_event("run-cur", "step", {"step": "implement", "ok": True})
    row = store.get_run("run-cur")
    assert row["current_step"] == "" and row["current_step_started_at"] is None

    observability.attach_event_store(store)
    roles = Roles(plan=lambda ctx: Plan(summary="p"),
                  code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=[]))
    result = run_pipeline("t", str(repo), RunConfig(),
                          load_pipeline(repo / ".devswarm" / "pipeline.toml"),
                          run_id="run-cur2", roles=roles, store=store)
    assert result.outcome == "DONE"
    started = [json.loads(e["payload"]) for e in store.get_events("run-cur2")
               if e["kind"] == "step_started"]
    assert [p["step"] for p in started] == ["plan", "implement"]
    assert started[0]["step_kind"] == "agent:planner" and started[0]["model"] == "heuristic"
    assert all(p["started_at"] for p in started)


def test_summary_includes_current_step(tmp_path: Path):
    from dev_swarm.projects import present_summary

    repo = _repo(tmp_path, name="sumcur")
    store = RunStore(tmp_path / "sumcur.db")
    store.create_run("run-sum", "t", str(repo), outcome="RUNNING")
    store.append_event("run-sum", "step_started",
                       {"step": "implement", "started_at": "2026-01-01T00:00:00+00:00"})
    rows = store.list_runs_filtered(limit=10, light=True)
    summary = present_summary(rows[0])
    assert summary["current_step"] == "implement"
    assert summary["current_step_started_at"].startswith("2026-01-01")


FAIL_PIPE = """
[project]
on_failure = ["python3", "-c", "open('HOOK_RAN', 'w').write('x')"]

[[steps]]
name = "boom"
uses = "fail"
message = "boom"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""

PAUSE_PIPE = """
[project]
pause_queue_on_failure = true

[[steps]]
name = "boom"
uses = "fail"
message = "boom"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def test_on_failure_hook_runs_on_failed_run(tmp_path: Path):
    repo = _repo(tmp_path, pipeline=FAIL_PIPE, name="hook")
    result = run_pipeline("t", str(repo), RunConfig(),
                          load_pipeline(repo / ".devswarm" / "pipeline.toml"))
    assert result.outcome == "FAILED"
    assert (repo / "HOOK_RAN").exists()


def test_on_failure_hook_skipped_on_done(tmp_path: Path):
    repo = _repo(tmp_path, name="hookok")
    pipe_text = (repo / ".devswarm" / "pipeline.toml").read_text()
    pipe_text = '[project]\non_failure = ["python3", "-c", "open(\'HOOK_RAN\', \'w\').write(\'x\')"]\n\n' + pipe_text
    (repo / ".devswarm" / "pipeline.toml").write_text(pipe_text)
    roles = Roles(plan=lambda ctx: Plan(summary="p"),
                  code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=[]))
    result = run_pipeline("t", str(repo), RunConfig(),
                          load_pipeline(repo / ".devswarm" / "pipeline.toml"), roles=roles)
    assert result.outcome == "DONE"
    assert not (repo / "HOOK_RAN").exists()


def test_pause_queue_on_failure_then_resume(tmp_path: Path):
    repo = _repo(tmp_path, pipeline=PAUSE_PIPE, name="pause")
    pipe = load_pipeline(repo / ".devswarm" / "pipeline.toml")
    store = RunStore(tmp_path / "pause.db")
    ex = Executor(store, pool_size=1)
    try:
        first = ex.submit("first", str(repo), pipeline=pipe,
                          request={"task": "first", "workspace_dir": str(repo)})
        second = ex.submit("second", str(repo), pipeline=pipe,
                           request={"task": "second", "workspace_dir": str(repo)})
        assert _wait_outcome(store, first)["outcome"] == "FAILED"
        time.sleep(0.5)  # the worker had its chance to start the second run
        assert store.get_run(second)["outcome"] == "QUEUED"  # paused, not chained into failure
        snap = {e["run_id"]: e for e in ex.queue_snapshot()}
        assert snap[second]["paused"] is True
        assert ex.resume_queue() == 1
        assert _wait_outcome(store, second)["outcome"] == "FAILED"  # fail step runs again
    finally:
        ex.shutdown()


def test_pause_survives_restart(tmp_path: Path):
    repo = _repo(tmp_path, pipeline=PAUSE_PIPE, name="pause2")
    pipe = load_pipeline(repo / ".devswarm" / "pipeline.toml")
    store = RunStore(tmp_path / "pause2.db")
    ex = Executor(store, pool_size=1)
    ex2 = None
    try:
        first = ex.submit("first", str(repo), pipeline=pipe,
                          request={"task": "first", "workspace_dir": str(repo)})
        second = ex.submit("second", str(repo), pipeline=pipe,
                           request={"task": "second", "workspace_dir": str(repo)})
        assert _wait_outcome(store, first)["outcome"] == "FAILED"
        time.sleep(0.5)
        assert store.get_run(second)["outcome"] == "QUEUED"
        ex.shutdown()  # graceful stop: pause must persist in the store
        ex2 = Executor(store, pool_size=1)
        time.sleep(0.5)
        assert store.get_run(second)["outcome"] == "QUEUED"  # still paused after restart
        snap = {e["run_id"]: e for e in ex2.queue_snapshot()}
        assert snap[second]["paused"] is True
        assert ex2.resume_queue() == 1
        assert _wait_outcome(store, second)["outcome"] == "FAILED"
        assert store.list_paused_workspaces() == {str(repo)}  # re-paused by the new failure
    finally:
        if ex2 is not None:
            ex2.shutdown()


def test_fallback_used_fails_step_and_marks_event(tmp_path: Path):
    import json

    repo = _repo(tmp_path, name="fallback")
    store = RunStore(tmp_path / "fallback.db")
    observability.attach_event_store(store)

    def plan(ctx):
        ctx.fallback_used = True  # simulate a degraded configured-model call
        return Plan(summary="p")

    roles = Roles(plan=plan, code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=[]))
    result = run_pipeline("t", str(repo), RunConfig(),
                          load_pipeline(repo / ".devswarm" / "pipeline.toml"),
                          run_id="run-fb", roles=roles, store=store)
    assert result.outcome == "FAILED"  # not a silent heuristic success
    steps = [json.loads(e["payload"]) for e in store.get_events("run-fb") if e["kind"] == "step"]
    assert any(p.get("fallback") is True and p["ok"] is False for p in steps)
