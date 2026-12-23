"""Risk assessment floors, conditional gates, and risk-gated auto-merge."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dev_swarm.agents import reviewer as reviewer_mod
from dev_swarm.agents.base import AgentContext
from dev_swarm.agents.reviewer import _ReviewLLM, risk_floor
from dev_swarm.config import load_pipeline
from dev_swarm.models import CodeChange, IntegrationResult, Plan, ReviewVerdict, RunConfig, TestReport
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.workspace import Workspace


def _git(d: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=d, check=True, capture_output=True)


def _repo(tmp_path: Path, pipeline: str, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    _git(d, "init", "-qb", "main")
    _git(d, "config", "user.email", "t@t.t")
    _git(d, "config", "user.name", "t")
    (d / "app.py").write_text("VALUE = 1\n")
    (d / "pipe.toml").write_text(pipeline)
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "init")
    return d


def test_risk_floor_signals():
    assert risk_floor(["src/app.py"], [("src/app.py", 3, 1)])[0] == "low"
    level, signals = risk_floor(["auth/login.py"], [("auth/login.py", 3, 1)])
    assert level == "medium" and any("auth" in s for s in signals)
    level, _ = risk_floor([".github/workflows/ci.yml"], [])
    assert level == "high"
    level, _ = risk_floor(["package-lock.json"], [])
    assert level == "medium"
    level, signals = risk_floor(["big.py"], [("big.py", 10, 900)])
    assert level == "high" and any("large diff" in s for s in signals)


def test_reviewer_floor_beats_model_optimism(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    d = _repo(tmp_path, "[[steps]]\nname = \"integrate\"\nuses = \"agent.integrator\"\n")
    (d / "auth").mkdir()
    (d / "auth" / "login.py").write_text("def login():\n    return True\n")
    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="r1", task="t")
    monkeypatch.setattr(reviewer_mod, "run_agent_llm",
                        lambda *a, **k: _ReviewLLM(approved=True, comments="ok", risk="low"))
    verdict = reviewer_mod.review(
        ctx, Plan(summary="p"),
        CodeChange(summary="c", changed_files=["auth/login.py"]),
        TestReport(passed=True, exit_code=0))
    assert verdict.approved is True
    assert verdict.risk == "medium"
    assert any("auth" in s for s in verdict.risk_signals)


GATE_PIPELINE = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[agents]]
name = "reviewer"
role = "reviewer"

[[agents]]
name = "tester"
role = "tester"

[[agents]]
name = "integrator"
role = "integrator"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[[steps]]
name = "test"
uses = "agent.tester"
argv = ["true"]

[[steps]]
name = "review"
uses = "agent.reviewer"

[[steps]]
name = "integrate"
uses = "agent.integrator"
gate_if = 'risk != "low"'

[done_when]
plan = false
tests_passed = false
approved = false
committed = true
"""


def _gate_run(tmp_path: Path, risk: str, name: str):
    d = _repo(tmp_path, GATE_PIPELINE, name=name)
    calls: list[str] = []

    def waiter(run_id, step):
        calls.append(step.name)
        return "approve"

    roles = Roles(
        plan=lambda ctx: Plan(summary="p"),
        code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=["app.py"]),
        review=lambda ctx, plan, change, report: ReviewVerdict(approved=True, risk=risk),
        integrate=lambda ctx: IntegrationResult(committed=True, branch="agent/x", commit="abc"),
    )
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(d / "pipe.toml"),
                          roles=roles, approval_waiter=waiter)
    return result, calls


def test_gate_if_low_skips_ask_high_asks(tmp_path: Path):
    result, calls = _gate_run(tmp_path, "low", "low")
    assert result.outcome == "DONE" and calls == []
    result, calls = _gate_run(tmp_path, "high", "high")
    assert result.outcome == "DONE" and calls == ["integrate"]


MERGE_PIPELINE = """
[project]
base_branch = "main"
auto_merge_below = "low"

[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[agents]]
name = "reviewer"
role = "reviewer"

[[agents]]
name = "tester"
role = "tester"

[[agents]]
name = "integrator"
role = "integrator"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[[steps]]
name = "test"
uses = "agent.tester"
argv = ["true"]

[[steps]]
name = "review"
uses = "agent.reviewer"

[[steps]]
name = "integrate"
uses = "agent.integrator"

[done_when]
plan = false
tests_passed = false
approved = true
committed = true
"""


def _merge_run(tmp_path: Path, risk: str | None, name: str):
    d = _repo(tmp_path, MERGE_PIPELINE, name=name)

    def code(ctx, plan, fb):
        (ctx.ws.root / "app.py").write_text("VALUE = 2\n")
        return CodeChange(summary="c", changed_files=["app.py"])

    roles = Roles(
        plan=lambda ctx: Plan(summary="p"),
        code=code,
        review=lambda ctx, plan, change, report: ReviewVerdict(approved=True, risk=risk or "low"),
        # integrator: real default implementation
    )
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(d / "pipe.toml"), roles=roles)
    return d, result


def test_auto_merge_low_risk_to_explicit_main(tmp_path: Path):
    d, result = _merge_run(tmp_path, "low", "merge-low")
    assert result.outcome == "DONE", result.error
    assert result.integration and result.integration.merged is True
    assert result.integration.merged_into == "main"
    main_app = subprocess.run(["git", "show", "main:app.py"], cwd=d,
                              capture_output=True, text=True).stdout
    assert "VALUE = 2" in main_app


def test_no_auto_merge_when_risk_above_threshold(tmp_path: Path):
    d, result = _merge_run(tmp_path, "high", "merge-high")
    assert result.outcome == "DONE", result.error
    assert result.integration and result.integration.merged is False
    main_app = subprocess.run(["git", "show", "main:app.py"], cwd=d,
                              capture_output=True, text=True).stdout
    assert "VALUE = 1" in main_app  # main untouched; change lives on task branch


def test_no_auto_merge_when_risk_unknown(tmp_path: Path):
    pipeline = MERGE_PIPELINE.replace('''[[steps]]
name = "test"
uses = "agent.tester"
argv = ["true"]

[[steps]]
name = "review"
uses = "agent.reviewer"

''', "")
    pipeline = pipeline.replace("approved = true", "approved = false")
    d = _repo(tmp_path, pipeline, name="merge-unknown")

    def code(ctx, plan, fb):
        (ctx.ws.root / "app.py").write_text("VALUE = 2\n")
        return CodeChange(summary="c", changed_files=["app.py"])

    roles = Roles(plan=lambda ctx: Plan(summary="p"), code=code)
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "DONE", result.error
    assert result.integration and result.integration.merged is False
