"""Review-only pipelines: reviewer without a preceding coder step."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dev_swarm.agents.reviewer import synthesize_change
from dev_swarm.config import load_pipeline
from dev_swarm.models import Plan, ReviewVerdict, RunConfig, TestReport
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.workspace import Workspace

REVIEW_ONLY = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "tester"
role = "tester"

[[agents]]
name = "reviewer"
role = "reviewer"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "checkout"
uses = "command"
argv = ["git", "checkout", "feature-x"]
on_fail = "abort"

[[steps]]
name = "test"
uses = "agent.tester"
argv = ["true"]

[[steps]]
name = "review"
uses = "agent.reviewer"

[done_when]
plan = true
tests_passed = true
approved = true
committed = false
"""


def _repo(tmp_path: Path, pipeline: str = REVIEW_ONLY) -> Path:
    d = tmp_path / "r"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "app.py").write_text("VALUE = 1\n")
    (d / "pipe.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=d, check=True)
    subprocess.run(["git", "checkout", "-qb", "feature-x"], cwd=d, check=True)
    (d / "app.py").write_text("VALUE = 2\n")
    (d / "newmod.py").write_text("X = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "feature work"], cwd=d, check=True)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=d, check=True)
    return d


def test_synthesize_change_from_branch_and_status(tmp_path: Path):
    d = _repo(tmp_path)
    subprocess.run(["git", "checkout", "-q", "feature-x"], cwd=d, check=True)
    change = synthesize_change(Workspace(str(d)))
    assert set(change.changed_files) == {"app.py", "newmod.py"}
    # uncommitted edit is included too
    (d / "app.py").write_text("VALUE = 3\n")
    change2 = synthesize_change(Workspace(str(d)))
    assert "app.py" in change2.changed_files


def test_review_only_pipeline_runs_without_coder(tmp_path: Path):
    d = _repo(tmp_path)
    captured: dict = {}

    def fake_review(ctx, plan, change, report):
        captured["files"] = list(change.changed_files)
        captured["summary"] = change.summary
        return ReviewVerdict(approved=True, comments="looks good")

    roles = Roles(plan=lambda ctx: Plan(summary="review feature-x"),
                  review=fake_review)
    result = run_pipeline("review feature-x", str(d), RunConfig(),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "DONE", result.error
    assert set(captured["files"]) == {"app.py", "newmod.py"}
    assert "review-only" in captured["summary"]


def test_review_without_plan_still_fails(tmp_path: Path):
    pipeline = REVIEW_ONLY.replace('[[steps]]\nname = "plan"\nuses = "agent.planner"\n\n', "")
    d = _repo(tmp_path, pipeline=pipeline)
    calls: list = []

    def fake_review(ctx, plan, change, report):
        calls.append(1)
        return ReviewVerdict(approved=True)

    roles = Roles(plan=lambda ctx: Plan(summary="p"), review=fake_review)
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "FAILED"
    assert "nothing to review" in result.error
    assert calls == []
