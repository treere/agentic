"""Configurable worktree support per project."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dev_swarm.config import effective_worktree, load_pipeline
from dev_swarm.models import Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_orchestration
from dev_swarm.service import create_app

PLAN_ONLY = """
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


def _write(tmp_path: Path, body: str, name: str = "p.toml") -> str:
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
    (d / "R").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def test_project_defaults_and_effective_matrix(tmp_path: Path):
    cfg = load_pipeline(_write(tmp_path, PLAN_ONLY))
    assert cfg.project.worktree_supported is True
    assert cfg.project.worktree_default is False
    assert effective_worktree(False, cfg) is False
    assert effective_worktree(True, cfg) is True

    cfg2 = load_pipeline(_write(tmp_path, "[project]\nworktree_default = true\n" + PLAN_ONLY, "d.toml"))
    assert effective_worktree(False, cfg2) is True

    cfg3 = load_pipeline(_write(tmp_path, "[project]\nworktree_supported = false\n" + PLAN_ONLY, "n.toml"))
    assert effective_worktree(False, cfg3) is False
    with pytest.raises(ValueError, match="does not support worktrees"):
        effective_worktree(True, cfg3)
    with pytest.raises(ValueError, match="worktree_default"):
        load_pipeline(_write(tmp_path,
                             "[project]\nworktree_supported = false\nworktree_default = true\n" + PLAN_ONLY,
                             "bad.toml"))


def test_orchestrator_rejects_worktree_when_project_forbids(git_repo: Path, tmp_path: Path):
    cfg = load_pipeline(_write(tmp_path, "[project]\nworktree_supported = false\n" + PLAN_ONLY))
    roles = Roles(plan=lambda ctx: Plan(summary="s"))
    res = run_orchestration("t", str(git_repo), RunConfig(worktree=True), roles=roles, pipeline=cfg)
    assert res.outcome == "FAILED"
    assert "does not support worktrees" in res.error


def test_orchestrator_default_on_runs_in_worktree(git_repo: Path, tmp_path: Path):
    cfg = load_pipeline(_write(tmp_path, "[project]\nworktree_default = true\n" + PLAN_ONLY))
    roles = Roles(plan=lambda ctx: Plan(summary="s"))
    res = run_orchestration("t", str(git_repo), RunConfig(worktree=False), roles=roles,
                            pipeline=cfg, run_id="wtdef1")
    assert res.outcome == "DONE", res.error
    assert not Path("/tmp/devswarm-wtdef1").exists()  # cleaned up afterwards


def test_projects_summary_exposes_worktree_flags(tmp_path: Path):
    root = tmp_path / "root"
    repo = root / "nowt"
    (repo / ".git").mkdir(parents=True)
    d = repo / ".devswarm"
    d.mkdir()
    (d / "pipeline.toml").write_text("[project]\nworktree_supported = false\n" + PLAN_ONLY)
    repo2 = root / "plain"
    (repo2 / ".git").mkdir(parents=True)
    client = TestClient(create_app(tmp_path / "w.db", allowed_roots=[str(root)]))
    projects = {p["name"]: p for p in client.get("/projects").json()}
    assert projects["nowt"]["worktree_supported"] is False
    assert projects["nowt"]["worktree_default"] is False
    assert projects["plain"]["worktree_supported"] is True
    assert projects["plain"]["worktree_default"] is False


def test_ui_worktree_hooks(tmp_path: Path):
    client = TestClient(create_app(tmp_path / "ui.db"))
    html = client.get("/").text
    assert 'id="fWorktree"' in html and 'id="fOpenPr"' in html
    js = client.get("/app.js").text
    assert "worktree_supported" in js and "worktree_default" in js and "pr_url" in js


def test_base_branch_effective_and_invalid_names(tmp_path: Path):
    from dev_swarm.config import effective_base_branch

    cfg = load_pipeline(_write(tmp_path, "[project]\nbase_branch = \"dev-base\"\n" + PLAN_ONLY, "bb.toml"))
    assert cfg.project.base_branch == "dev-base"
    assert effective_base_branch("", cfg) == "dev-base"
    assert effective_base_branch("release/1.0", cfg) == "release/1.0"
    with pytest.raises(ValueError, match="invalid base"):
        effective_base_branch("../evil", cfg)
    with pytest.raises(ValueError, match="invalid base_branch"):
        load_pipeline(_write(tmp_path, "[project]\nbase_branch = \"../evil\"\n" + PLAN_ONLY, "badbb.toml"))


def test_orchestrator_missing_base_branch_fails(git_repo: Path, tmp_path: Path):
    cfg = load_pipeline(_write(tmp_path, PLAN_ONLY))
    roles = Roles(plan=lambda ctx: Plan(summary="s"))
    res = run_orchestration("t", str(git_repo), RunConfig(base_branch="no-such-branch"),
                            roles=roles, pipeline=cfg)
    assert res.outcome == "FAILED" and "base branch not found" in res.error


def _branch_with_commit(repo: Path, name: str, filename: str, content: str) -> str:
    subprocess.run(["git", "checkout", "-qb", name], cwd=repo, check=True, capture_output=True)
    (repo / filename).write_text(content)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", name], cwd=repo, check=True, capture_output=True)
    tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    return tip


FLOW_PIPELINE = """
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
plan = false
tests_passed = false
approved = false
committed = false
"""


def test_inplace_base_branch_checkout_and_dirty_refusal(git_repo: Path, tmp_path: Path):
    tip = _branch_with_commit(git_repo, "feature-x", "feat.txt", "feat\n")
    seen: dict = {}

    def code(ctx, plan, fb):
        seen["head"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ctx.ws.root),
                                      capture_output=True, text=True).stdout.strip()
        from dev_swarm.models import CodeChange

        return CodeChange(summary="c", changed_files=[])

    cfg = load_pipeline(_write(tmp_path, FLOW_PIPELINE, "inplace.toml"))
    roles = Roles(plan=lambda ctx: Plan(summary="s"), code=code)
    res = run_orchestration("t", str(git_repo), RunConfig(base_branch="feature-x"),
                            roles=roles, pipeline=cfg, run_id="bbinplace1")
    assert res.outcome == "DONE", res.error
    assert seen["head"] == tip

    # dirty tree -> refuse to switch, branch unchanged
    subprocess.run(["git", "checkout", "-q", "main"], cwd=git_repo, check=True)
    (git_repo / "R").write_text("dirty\n")
    res2 = run_orchestration("t2", str(git_repo), RunConfig(base_branch="feature-x"),
                             roles=roles, pipeline=cfg, run_id="bbdirty1")
    assert res2.outcome == "FAILED" and "uncommitted changes" in res2.error
    cur = subprocess.run(["git", "branch", "--show-current"], cwd=git_repo,
                         capture_output=True, text=True).stdout.strip()
    assert cur == "main"
    (git_repo / "R").write_text("x\n")


def test_worktree_starts_from_base_branch(git_repo: Path, tmp_path: Path):
    tip = _branch_with_commit(git_repo, "base2", "base.txt", "base\n")
    seen: dict = {}

    def code(ctx, plan, fb):
        seen["head"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ctx.ws.root),
                                      capture_output=True, text=True).stdout.strip()
        seen["in_wt"] = "devswarm-" in str(ctx.ws.root)
        from dev_swarm.models import CodeChange

        return CodeChange(summary="c", changed_files=[])

    cfg = load_pipeline(_write(tmp_path, FLOW_PIPELINE, "wtbase.toml"))
    roles = Roles(plan=lambda ctx: Plan(summary="s"), code=code)
    res = run_orchestration("t", str(git_repo), RunConfig(worktree=True, base_branch="base2"),
                            roles=roles, pipeline=cfg, run_id="bbwt1")
    assert res.outcome == "DONE", res.error
    assert seen["head"] == tip and seen["in_wt"] is True
    assert res.workspace_dir == str(git_repo.resolve()) or res.workspace_dir == str(git_repo)


def test_projects_summary_includes_base_branch(tmp_path: Path):
    root = tmp_path / "root"
    repo = root / "withbase"
    (repo / ".git").mkdir(parents=True)
    d = repo / ".devswarm"
    d.mkdir()
    (d / "pipeline.toml").write_text("[project]\nbase_branch = \"release\"\n" + PLAN_ONLY)
    client = TestClient(create_app(tmp_path / "w2.db", allowed_roots=[str(root)]))
    projects = {p["name"]: p for p in client.get("/projects").json()}
    assert projects["withbase"]["base_branch"] == "release"


def test_failed_worktree_create_attempts_cleanup(tmp_path: Path, monkeypatch):
    import subprocess as _sp

    from dev_swarm import orchestrator as orch_mod
    from dev_swarm.models import RunResult
    from dev_swarm.workspace import Workspace

    d = tmp_path / "r"
    d.mkdir()
    _sp.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    removed: list[str] = []

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(orch_mod.tools_git, "worktree_add", boom)
    monkeypatch.setattr(orch_mod.tools_git, "worktree_remove",
                        lambda ws, path: removed.append(path))
    result = RunResult(task="t", workspace_dir=str(d), run_id="testrun123")
    _exec_ws, wt_path, early = orch_mod._prepare_execution(
        Workspace(str(d)), "t", result, True, "")
    assert early is not None and early.outcome == "FAILED"
    assert removed == [wt_path]
