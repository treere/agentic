"""Git closure: PR creation, worktree isolation, branch cleanup."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from dev_swarm.agents.base import AgentContext
from dev_swarm.agents.integrator import integrate
from dev_swarm.cli import main as cli_main
from dev_swarm.config import load_pipeline
from dev_swarm.executor import Executor
from dev_swarm.models import RunConfig
from dev_swarm.store import RunStore
from dev_swarm.workspace import Workspace


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    _git(d, "init", "-qb", "main")
    _git(d, "config", "user.email", "t@t.t")
    _git(d, "config", "user.name", "t")
    (d / "README.md").write_text("hi\n")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "init")
    return d


def _bare_remote(tmp_path: Path, repo: Path) -> Path:
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    _git(repo, "remote", "add", "origin", str(bare))
    return bare


def _fake_gh(tmp_path: Path, calls: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "gh"
    script.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\necho "https://github.com/x/y/pull/42"\n')
    script.chmod(0o755)
    return bindir


def test_integrator_opens_pr_with_fake_gh(tmp_path: Path, monkeypatch):
    repo = _repo(tmp_path)
    _bare_remote(tmp_path, repo)
    calls = tmp_path / "gh-calls.txt"
    bindir = _fake_gh(tmp_path, calls)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    (repo / "new.txt").write_text("hello\n")
    ctx = AgentContext(ws=Workspace(repo),
                       config=RunConfig(allow_push=True, open_pr=True),
                       run_id="run1", task="add file")
    res = integrate(ctx)
    assert res.committed and res.pushed, res.error
    assert res.pr_url == "https://github.com/x/y/pull/42"
    assert "pr create" in calls.read_text()
    assert res.branch == "agent/run1-add-file"


def test_integrator_missing_cli_warns_but_commits(tmp_path: Path, monkeypatch):
    repo = _repo(tmp_path)
    _bare_remote(tmp_path, repo)
    bindir = tmp_path / "onlygit"
    bindir.mkdir()
    (bindir / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
    monkeypatch.setenv("PATH", str(bindir))
    (repo / "new.txt").write_text("hello\n")
    ctx = AgentContext(ws=Workspace(repo),
                       config=RunConfig(allow_push=True, open_pr=True),
                       run_id="run2", task="add file")
    res = integrate(ctx)
    assert res.committed and res.pr_url == ""
    assert any("gh" in w for w in ctx.runtime_warnings)


def test_integrator_pr_requires_push(tmp_path: Path, monkeypatch):
    repo = _repo(tmp_path)
    _bare_remote(tmp_path, repo)
    calls = tmp_path / "gh-calls.txt"
    bindir = _fake_gh(tmp_path, calls)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    (repo / "new.txt").write_text("hello\n")
    ctx = AgentContext(ws=Workspace(repo),
                       config=RunConfig(allow_push=False, open_pr=True),
                       run_id="run3", task="add file")
    res = integrate(ctx)
    assert res.committed and not res.pushed and res.pr_url == ""
    assert not calls.exists()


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


def test_two_worktree_runs_parallel_same_repo(tmp_path: Path):
    repo = _repo(tmp_path)
    cfg = tmp_path / "wt.toml"
    cfg.write_text(PLAN_ONLY)
    store = RunStore(tmp_path / "wt.db")
    ex = Executor(store, pipeline=load_pipeline(cfg))
    try:
        id1 = ex.submit("one", str(repo), RunConfig(worktree=True))
        id2 = ex.submit("two", str(repo), RunConfig(worktree=True))  # would 409 in-place
        for rid in (id1, id2):
            deadline = time.time() + 60
            while time.time() < deadline:
                row = store.get_run(rid)
                if row and row["outcome"] not in ("RUNNING", "QUEUED"):
                    break
                time.sleep(0.3)
            assert row and row["outcome"] == "DONE", (rid, row)
            assert row["workspace_dir"] == str(repo.resolve())  # grouped by repo, not worktree
            assert not Path(f"/tmp/devswarm-{rid}").exists()
    finally:
        ex.shutdown()


def test_cleanup_branches_preview_and_execute(tmp_path: Path, capsys):
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-qb", "agent/old")
    (repo / "old.txt").write_text("old\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "old work")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--ff-only", "agent/old")
    _git(repo, "checkout", "-qb", "agent/fresh")
    (repo / "fresh.txt").write_text("fresh\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fresh work")
    _git(repo, "checkout", "-q", "main")

    assert cli_main(["cleanup-branches", "--dir", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "agent/old" in out and "agent/fresh" not in out
    branches = subprocess.run(["git", "branch", "--list", "agent/*"], cwd=repo,
                              capture_output=True, text=True).stdout
    assert "agent/old" in branches  # preview deleted nothing

    assert cli_main(["cleanup-branches", "--dir", str(repo), "--yes"]) == 0
    branches = subprocess.run(["git", "branch", "--list", "agent/*"], cwd=repo,
                              capture_output=True, text=True).stdout
    assert "agent/old" not in branches and "agent/fresh" in branches

    assert cli_main(["cleanup-branches", "--dir", str(repo), "--all-agent", "--yes"]) == 0
    branches = subprocess.run(["git", "branch", "--list", "agent/*"], cwd=repo,
                              capture_output=True, text=True).stdout
    assert "agent/" not in branches
