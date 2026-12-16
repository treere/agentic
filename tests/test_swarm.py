"""Automated checks: guards, timeout, orchestration, git policy."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dev_swarm import tools_cmd, tools_git
from dev_swarm.api import run_task
from dev_swarm.models import CodeChange, Plan, ReviewVerdict, RunConfig, TestReport
from dev_swarm.observability import redact
from dev_swarm.orchestrator import Roles, run_orchestration
from dev_swarm.workspace import PathEscapeError, Workspace


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=d, check=True, capture_output=True)
    return d


def test_workspace_escape_blocked(tmp_path: Path):
    ws = Workspace(tmp_path)
    with pytest.raises(PathEscapeError):
        ws.resolve("../outside.txt")
    # symlink pointing outside must also be rejected
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("x")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(PathEscapeError):
        ws.resolve("link.txt")


def test_command_timeout(tmp_path: Path):
    ws = Workspace(tmp_path)
    res = tools_cmd.run_command(ws, ["sleep", "2"], timeout=0.2)
    assert res.timed_out
    assert res.exit_code == 124


def test_git_policy_refuses_default_branch_push(git_repo: Path):
    ws = Workspace(git_repo)
    with pytest.raises(tools_git.GitPolicyError):
        tools_git.push(ws, "main", allow_push=True)
    with pytest.raises(tools_git.GitPolicyError):
        tools_git.push(ws, "agent/x", allow_push=False)


def test_orchestrator_retry_then_done(git_repo: Path):
    calls = {"test": 0}

    def flaky_test(ctx):
        calls["test"] += 1
        if calls["test"] == 1:
            return TestReport(passed=False, error="boom")
        return TestReport(passed=True, command="ok", exit_code=0)

    roles = Roles(
        plan=lambda ctx: Plan(summary="s", steps=["a"]),
        code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=["f.txt"]),
        test=flaky_test,
        review=lambda ctx, p, c, r: ReviewVerdict(approved=True),
        integrate=lambda ctx: __import__("dev_swarm.agents.integrator", fromlist=["integrate"]).integrate(ctx),
    )
    # real file change so integration has something to commit
    (git_repo / "f.txt").write_text("v1")
    res = run_orchestration("add f", str(git_repo), RunConfig(max_iterations=3), roles=roles)
    assert res.outcome == "DONE", res.error
    assert res.iterations == 1
    assert res.integration and res.integration.committed


def test_orchestrator_no_verification_never_done(git_repo: Path):
    res = run_task("do thing", str(git_repo), RunConfig())
    assert res.outcome == "FAILED"
    assert "verification" in res.error.lower()


def test_orchestrator_budget_exhausted(git_repo: Path):
    roles = Roles(
        plan=lambda ctx: Plan(summary="s"),
        code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=["f.txt"]),
        test=lambda ctx: TestReport(passed=False, error="always red"),
        review=lambda ctx, p, c, r: ReviewVerdict(approved=True),
        integrate=lambda ctx: __import__("dev_swarm.agents.integrator", fromlist=["integrate"]).integrate(ctx),
    )
    res = run_orchestration("x", str(git_repo), RunConfig(max_iterations=1), roles=roles)
    assert res.outcome == "FAILED"


def test_reviewer_is_read_only(git_repo: Path):
    from dev_swarm.agents import reviewer as rev

    ws = Workspace(git_repo)
    (git_repo / "code.py").write_text("print(1)\n")
    before = (git_repo / "code.py").read_text()
    ctx = type("C", (), {"ws": ws, "config": RunConfig(), "run_id": "r", "task": "t"})()
    verdict = rev.review(ctx, Plan(summary="s"), CodeChange(summary="c", changed_files=["code.py"]),
                         TestReport(passed=True, command="true", exit_code=0))
    assert isinstance(verdict.approved, bool)
    assert (git_repo / "code.py").read_text() == before


def test_redaction():
    assert "sk-abc" not in redact("api_key = sk-abcdef123456")
    assert redact("nothing secret here") == "nothing secret here"


def test_diff_has_deletions_detects_test_rewrites(tmp_path):
    import subprocess
    from dev_swarm import tools_git
    from dev_swarm.workspace import Workspace

    d = tmp_path / "r"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    (d / "test_x.py").write_text("def test_a():\n    assert 1 == 1\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    ws = Workspace(d)
    assert tools_git.diff_has_deletions(ws, ["test_x.py"]) is False
    # pure addition: new assertions appended
    (d / "test_x.py").write_text("def test_a():\n    assert 1 == 1\n\n\ndef test_b():\n    assert 2 == 2\n")
    assert tools_git.diff_has_deletions(ws, ["test_x.py"]) is False
    # modification of an existing line -> deletions present
    (d / "test_x.py").write_text("def test_a():\n    assert 1 == 2\n")
    assert tools_git.diff_has_deletions(ws, ["test_x.py"]) is True
    # empty path list is safe
    assert tools_git.diff_has_deletions(ws, []) is False


def test_reviewer_allows_additive_tests_but_rejects_rewrites(tmp_path):
    import subprocess
    from dev_swarm.agents import reviewer as rev
    from dev_swarm.models import CodeChange, Plan, ReviewVerdict, RunConfig, TestReport
    from dev_swarm.workspace import Workspace

    d = tmp_path / "r2"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    (d / "test_y.py").write_text("def test_a():\n    assert 1 == 1\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    ws = Workspace(d)
    rep = TestReport(passed=True, command="pytest", exit_code=0)

    def fake_ctx():
        return type("C", (), {"ws": ws, "config": RunConfig(), "run_id": "r", "task": "add tests"})()

    # additive change -> approved
    (d / "test_y.py").write_text("def test_a():\n    assert 1 == 1\n\n\ndef test_b():\n    assert 2 == 2\n")
    v = rev.review(fake_ctx(), Plan(summary="s"), CodeChange(summary="c", changed_files=["test_y.py"]), rep)
    assert isinstance(v, ReviewVerdict) and v.approved, v.comments

    # rewriting an existing test -> rejected with append-only message
    (d / "test_y.py").write_text("def test_a():\n    assert 1 == 2\n")
    v = rev.review(fake_ctx(), Plan(summary="s"), CodeChange(summary="c", changed_files=["test_y.py"]), rep)
    assert not v.approved and "append-only" in v.comments
