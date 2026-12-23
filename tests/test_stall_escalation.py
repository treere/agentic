"""Stall escalation: identical-failure streak -> approval gate instead of fail."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dev_swarm.config import load_pipeline
from dev_swarm.models import Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_pipeline

PIPELINE = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "boom"
uses = "command"
argv = ["python3", "boom.py"]
on_fail = "retry_step"
retry = 10
retry_from = "boom"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path, script: str, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    (d / "boom.py").write_text(script)
    (d / "pipe.toml").write_text(PIPELINE)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _run(d: Path, waiter, stall_after: int):
    roles = Roles(plan=lambda ctx: Plan(summary="p"))
    return run_pipeline("t", str(d),
                        RunConfig(max_iterations=10, stall_gate_after=stall_after),
                        load_pipeline(d / "pipe.toml"), roles=roles,
                        approval_waiter=waiter)


def test_stall_approve_resumes_and_succeeds(tmp_path: Path):
    script = (
        "import pathlib\n"
        "p = pathlib.Path('counter.txt')\n"
        "n = len(p.read_text()) if p.exists() else 0\n"
        "p.write_text(p.read_text() + 'x' if p.exists() else 'x')\n"
        "print('boom deterministic failure')\n"
        "import sys; sys.exit(0 if n >= 2 else 1)\n"
    )
    d = _repo(tmp_path, script)
    calls: list[str] = []

    def waiter(run_id, step):
        calls.append(step.name)
        return "approve"

    result = _run(d, waiter, stall_after=2)
    assert result.outcome == "DONE", result.error
    assert calls == ["boom"]
    assert (d / "counter.txt").read_text() == "xxx"  # fail, fail, succeed


def test_stall_reject_fails_no_progress(tmp_path: Path):
    script = "print('boom deterministic failure')\nimport sys; sys.exit(1)\n"
    d = _repo(tmp_path, script, name="rej")
    result = _run(d, lambda rid, step: "reject", stall_after=2)
    assert result.outcome == "FAILED"
    assert "no progress" in result.error


def test_stall_threshold_waits_for_third_identical(tmp_path: Path):
    script = (
        "import pathlib\n"
        "p = pathlib.Path('counter.txt')\n"
        "p.write_text((p.read_text() if p.exists() else '') + 'x')\n"
        "print('boom deterministic failure')\n"
        "import sys; sys.exit(1)\n"
    )
    d = _repo(tmp_path, script, name="thr")
    seen_at_call: list[int] = []

    def waiter(run_id, step):
        seen_at_call.append(len((d / "counter.txt").read_text()))
        return "reject"

    result = _run(d, waiter, stall_after=3)
    assert result.outcome == "FAILED"
    assert seen_at_call == [3]  # escalated only at the third identical failure


def test_stall_gate_without_waiter_falls_back_to_fail(tmp_path: Path):
    script = "print('boom deterministic failure')\nimport sys; sys.exit(1)\n"
    d = _repo(tmp_path, script, name="nowait")
    result = _run(d, None, stall_after=2)
    assert result.outcome == "FAILED"
    assert "no progress" in result.error
