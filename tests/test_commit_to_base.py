"""commit_to_base policy: direct commits, idempotent retry, push/PR semantics."""

from __future__ import annotations

import subprocess
from pathlib import Path

from dev_swarm.agents.base import AgentContext
from dev_swarm.agents.integrator import integrate
from dev_swarm.config import effective_worktree, load_pipeline
from dev_swarm.models import CodeChange, Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.workspace import Workspace

PIPELINE = """
[project]
commit_to_base = true

[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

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
name = "integrate"
uses = "agent.integrator"

[done_when]
plan = true
tests_passed = false
approved = false
committed = true
"""


def _git(d: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=d, check=True, capture_output=True)


def _repo(tmp_path: Path, branch: str = "main") -> Path:
    d = tmp_path / "r"
    d.mkdir(parents=True)
    _git(d, "init", "-qb", "main")
    _git(d, "config", "user.email", "t@t.t")
    _git(d, "config", "user.name", "t")
    (d / "app.py").write_text("VALUE = 1\n")
    (d / "pipe.toml").write_text(PIPELINE)
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "init")
    if branch != "main":
        _git(d, "checkout", "-qb", branch)
    return d


def _ctx(d: Path, **kw) -> AgentContext:
    return AgentContext(ws=Workspace(str(d)), config=kw.pop("config", RunConfig()),
                        run_id=kw.pop("run_id", "abc123"), task="direct work",
                        commit_to_base=True, **kw)


def test_direct_commit_on_current_branch_no_task_branch(tmp_path: Path):
    d = _repo(tmp_path, branch="notes")
    (d / "app.py").write_text("VALUE = 2\n")
    result = integrate(_ctx(d))
    assert result.committed is True
    assert result.branch == "notes"
    assert result.merged is False
    branches = subprocess.run(["git", "branch", "--list", "agent/*"], cwd=d,
                              capture_output=True, text=True).stdout.strip()
    assert branches == ""
    assert "VALUE = 2" in (d / "app.py").read_text()


def test_direct_retry_reuses_commit(tmp_path: Path):
    d = _repo(tmp_path, branch="notes")
    (d / "app.py").write_text("VALUE = 2\n")
    first = integrate(_ctx(d))
    second = integrate(_ctx(d))
    assert first.committed is True and second.committed is True
    assert second.commit == first.commit  # reused, not "nothing to commit"


def test_direct_on_default_branch_warns_and_skips_push(tmp_path: Path):
    d = _repo(tmp_path, branch="main")
    (d / "app.py").write_text("VALUE = 2\n")
    ctx = _ctx(d, config=RunConfig(allow_push=True, open_pr=True))
    result = integrate(ctx)
    assert result.committed is True
    assert result.pushed is False and result.pr_url == ""
    warnings = " ".join(ctx.runtime_warnings)
    assert "default branch" in warnings
    assert "open_pr skipped" in warnings


def test_direct_detached_head_fails(tmp_path: Path):
    d = _repo(tmp_path, branch="notes")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=d,
                         capture_output=True, text=True).stdout.strip()
    _git(d, "checkout", "-q", sha)
    (d / "app.py").write_text("VALUE = 2\n")
    result = integrate(_ctx(d))
    assert result.committed is False
    assert "named current branch" in result.error


def test_worktree_forbidden_under_policy(tmp_path: Path):
    d = _repo(tmp_path)
    cfg = load_pipeline(d / "pipe.toml")
    assert cfg.project.commit_to_base is True
    try:
        effective_worktree(True, cfg)
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "commit_to_base" in str(exc)

    # and a full pipeline run with worktree=True fails cleanly
    roles = Roles(plan=lambda ctx: Plan(summary="p"),
                  code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=[]))
    result = run_pipeline("t", str(d), RunConfig(worktree=True), cfg, roles=roles)
    assert result.outcome == "FAILED"
    assert "commit_to_base" in result.error


def test_policy_off_unchanged(tmp_path: Path):
    d = _repo(tmp_path, branch="notes")
    (d / "app.py").write_text("VALUE = 2\n")
    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="abc123",
                       task="direct work", commit_to_base=False)
    result = integrate(ctx)
    assert result.committed is True
    assert result.branch.startswith("agent/abc123-")
