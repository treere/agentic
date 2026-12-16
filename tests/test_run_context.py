"""Rich step feedback: verdicts and outputs reach the next agent whole."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dev_swarm.models import CodeChange, IntegrationResult, Plan, ReviewVerdict, RunConfig, TestReport
from dev_swarm.orchestrator import (
    BRIEF_BUDGET,
    AttemptRecord,
    Roles,
    _RunContext,
    build_coder_brief,
    run_orchestration,
)


def write_cfg(tmp_path: Path, body: str, name: str = "p.toml") -> str:
    p = tmp_path / name
    p.write_text(body)
    return str(p)


MIN_AGENTS = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"
"""


def _git_repo(path: Path) -> Path:
    path.mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    (path / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=path, check=True)
    return path


def test_full_retry_flow_carries_verdict_and_output(tmp_path: Path):
    repo = _git_repo(tmp_path / "repo")
    fbs: list[str] = []
    calls = {"test": 0, "review": 0}

    def fake_test(_ctx):
        calls["test"] += 1
        if calls["test"] == 1:
            return TestReport(passed=False, error="red suite", output_tail="FAIL: MARKER-OUTPUT boom")
        return TestReport(passed=True, command="true", exit_code=0)

    def fake_review(_ctx, _p, _c, _r):
        calls["review"] += 1
        if calls["review"] == 1:
            return ReviewVerdict(approved=False, comments="REJ-COMMENT here",
                                 requested_changes=["REQ-FIX-1: handle empty input"])
        return ReviewVerdict(approved=True, comments="looks good")

    roles = Roles(
        plan=lambda ctx: Plan(summary="s"),
        code=lambda ctx, plan, fb: (fbs.append(fb), CodeChange(summary="c", changed_files=["f.txt"]))[1],
        test=fake_test,
        review=fake_review,
        integrate=lambda ctx: IntegrationResult(committed=True, branch="b", commit="c"),
    )
    cfg = write_cfg(tmp_path, MIN_AGENTS + """
[[agents]]
name = "tester"
role = "tester"

[[agents]]
name = "reviewer"
role = "reviewer"

[[agents]]
name = "integrator"
role = "integrator"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"
on_fail = "retry_step"
retry_from = "implement"

[[steps]]
name = "test"
uses = "agent.tester"
on_fail = "retry_step"
retry_from = "implement"

[[steps]]
name = "review"
uses = "agent.reviewer"
on_fail = "retry_step"
retry_from = "implement"

[[steps]]
name = "integrate"
uses = "agent.integrator"

[done_when]
plan = true
tests_passed = true
approved = true
committed = true
""", "flow.toml")
    from dev_swarm.config import load_pipeline

    res = run_orchestration("t", str(repo), RunConfig(max_iterations=5),
                            roles=roles, pipeline=load_pipeline(cfg))
    assert res.outcome == "DONE", res.error
    assert len(fbs) == 3, fbs  # initial + after test fail + after review reject
    assert "MARKER-OUTPUT" in fbs[1]  # test output reaches the retry...
    assert "REQ-FIX-1" in fbs[2] and "REJ-COMMENT" in fbs[2]  # ...whole verdict too
    assert "MARKER-OUTPUT" in fbs[2]  # history accumulates, oldest kept while in budget


def test_command_output_visible_to_later_coder(tmp_path: Path):
    repo = _git_repo(tmp_path / "repo2")
    fbs: list[str] = []
    roles = Roles(
        plan=lambda ctx: Plan(summary="s"),
        code=lambda ctx, plan, fb: (fbs.append(fb), CodeChange(summary="c", changed_files=[]))[1],
    )
    cfg = write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"
on_fail = "retry_step"
retry_from = "implement"

[[steps]]
name = "lint"
uses = "command"
argv = ["sh", "-c", "echo LINT-MARKER-VISIBLE; exit 1"]
on_fail = "retry_step"
retry_from = "implement"
retry = 1

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""", "cmd.toml")
    from dev_swarm.config import load_pipeline

    res = run_orchestration("t", str(repo), RunConfig(), roles=roles, pipeline=load_pipeline(cfg))
    assert res.outcome == "FAILED"  # lint always red
    assert len(fbs) == 2
    assert "LINT-MARKER-VISIBLE" in fbs[1]


def test_brief_budget_caps_oldest_first():
    ctx = _RunContext(
        feedback="latest boom",
        verdict=ReviewVerdict(approved=False, comments="C" * 3000, requested_changes=["fix it"]),
        report=TestReport(passed=False, command="pytest", exit_code=1,
                          output_tail="T" * 3000, error="red"),
        command_outputs={f"cmd{i}": f"output-{i} " + "x" * 500 for i in range(5)},
        attempts=[AttemptRecord(step=f"s{i}", kind="command", ok=False, summary=f"ATT-{i} marker",
                                detail="d" * 300) for i in range(25)],
    )
    brief = build_coder_brief(ctx)
    assert len(brief) <= BRIEF_BUDGET + 50  # + truncation marker slack
    assert "ATT-24 marker" in brief  # newest history kept
    assert "ATT-0 marker" not in brief  # oldest dropped
    assert "fix it" in brief  # verdict requested changes survive


def test_brief_redacts_secrets():
    ctx = _RunContext(
        feedback="",
        command_outputs={"lint": 'config loaded\napi_key = "sk-abcdef123456789"\ndone'},
    )
    brief = build_coder_brief(ctx)
    assert "sk-abcdef123456789" not in brief
    assert "***REDACTED***" in brief


def test_empty_context_gives_empty_brief():
    assert build_coder_brief(_RunContext()) == ""
