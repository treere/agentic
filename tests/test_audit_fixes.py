"""Regression tests for the audit-fixes batch (20 findings)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from dev_swarm import tools_fs, tools_git
from dev_swarm.agents import coder as coder_mod
from dev_swarm.agents.base import AgentContext
from dev_swarm.agents.integrator import integrate
from dev_swarm.agents.reviewer import review
from dev_swarm.models import CodeChange, Plan, ReviewVerdict, RunConfig, RunResult, TestReport
from dev_swarm.observability import redact
from dev_swarm.orchestrator import WorkspaceBusyError, _cancelled, _fail, _lock, _unlock, run_pipeline
from dev_swarm.store import RunStore
from dev_swarm.tools_cmd import run_command
from dev_swarm.workspace import Workspace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _repo(tmp_path: Path, files: dict[str, str] | None = None, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    for rel, content in (files or {"f.txt": "one\n"}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _git(d: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=d, check=True, capture_output=True)


# 1: big output must not deadlock the command runner -----------------------

def test_big_output_completes_without_timeout(tmp_path: Path):
    ws = Workspace(str(_repo(tmp_path)))
    start = time.monotonic()
    res = run_command(ws, [sys.executable, "-c", "print('x' * 200000)"], timeout=20)
    assert time.monotonic() - start < 15
    assert not res.timed_out and res.exit_code == 0
    assert len(res.stdout) == 8000


# 2: writes inside .git are rejected ---------------------------------------

def test_write_file_rejects_git_paths(tmp_path: Path):
    ws = Workspace(str(_repo(tmp_path)))
    with pytest.raises(ValueError, match=r"\.git"):
        tools_fs.write_file(ws, ".git/hooks/pre-commit", "#!/bin/sh\n")
    with pytest.raises(ValueError, match=r"\.git"):
        tools_fs.write_file(ws, "sub/.git/config", "x")
    assert tools_fs.write_file(ws, ".gitignore", "*.pyc\n") == ".gitignore"


# 3: flock is released when the holder dies ---------------------------------

def test_lock_released_on_owner_crash(tmp_path: Path):
    repo = _repo(tmp_path)
    code = (
        "import os, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from dev_swarm.workspace import Workspace\n"
        "from dev_swarm.orchestrator import _lock\n"
        "_lock(Workspace(sys.argv[1]))\n"
        "print('locked', flush=True)\n"
        "os._exit(0)\n"  # hard crash: no unlock, no cleanup
    )
    proc = subprocess.run([sys.executable, "-c", code, str(repo)],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0 and "locked" in proc.stdout
    ws = Workspace(str(repo))
    _lock(ws)  # must succeed: the OS released the dead child's flock
    with pytest.raises(WorkspaceBusyError):
        _lock(ws)
    _unlock(ws)
    _lock(ws)
    _unlock(ws)


# 5: coder patches are atomic ----------------------------------------------

def test_coder_patch_failure_applies_nothing(tmp_path: Path):
    d = _repo(tmp_path, {"a.txt": "alpha\n", "b.txt": "beta\n"})
    ws = Workspace(str(d))
    ctx = AgentContext(ws=ws, config=RunConfig(), run_id="test123", task="t")
    fake = coder_mod._CoderLLM(summary="s", edits=[
        coder_mod.PatchEdit(path="a.txt", find="alpha", replace="CHANGED"),
        coder_mod.PatchEdit(path="b.txt", find="missing-anchor", replace="x"),
    ])
    with patch.object(coder_mod, "run_agent_llm", return_value=fake):
        with pytest.raises(RuntimeError):
            coder_mod.apply_changes(ctx, Plan(summary="p"))
    assert (d / "a.txt").read_text() == "alpha\n"
    assert (d / "b.txt").read_text() == "beta\n"


# 6: integrator retry reuses the existing branch commit ---------------------

def test_integrator_retry_reuses_existing_commit(tmp_path: Path):
    d = _repo(tmp_path)
    ws = Workspace(str(d))
    branch = tools_git.task_branch_name("abc123", "Fix the thing")
    tools_git.create_branch(ws, branch)
    (d / "f.txt").write_text("two\n")
    tip = tools_git.commit_all(ws, "agent work")
    subprocess.run(["git", "checkout", "-q", "main"], cwd=d, check=True)
    ctx = AgentContext(ws=ws, config=RunConfig(), run_id="abc123", task="Fix the thing")
    result = integrate(ctx)
    assert result.committed is True
    assert result.commit == tip
    assert result.base_commit and result.base_commit != tip


# 4: workspace .env secrets are registered for redaction --------------------

def test_executor_registers_env_secrets_for_redaction(tmp_path: Path):
    secret = "correct-horse-42-secret"
    d = _repo(tmp_path, {"f.txt": "x\n", ".env": f"SESSION_SECRET={secret}\n"})
    from dev_swarm.executor import Executor

    store = RunStore(tmp_path / "s.db")
    ex = Executor(store)
    try:
        ex.submit("hello", str(d))
        redacted = redact(f"assert x == '{secret}'")
        assert secret not in redacted and "***REDACTED***" in redacted
    finally:
        ex.shutdown()


# 13: a later coder step invalidates an earlier passing test ----------------

def test_verified_cleared_by_later_coder(tmp_path: Path):
    d = _repo(tmp_path)
    cfg = tmp_path / "pipe.toml"
    cfg.write_text("""
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "tester"
role = "tester"

[[agents]]
name = "coder"
role = "coder"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "test"
uses = "agent.tester"

[[steps]]
name = "code"
uses = "agent.coder"

[done_when]
plan = true
tests_passed = true
approved = false
committed = false
""")
    from dev_swarm.config import load_pipeline
    from dev_swarm.orchestrator import Roles

    roles = Roles(
        plan=lambda ctx: Plan(summary="p"),
        test=lambda ctx: TestReport(passed=True, exit_code=0),
        code=lambda ctx, plan, fb: CodeChange(summary="c", changed_files=["f.txt"]),
    )
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(cfg), roles=roles)
    assert result.outcome == "FAILED"
    assert "tests_passed" in result.error


# 18: fail/cancel notes inspect the executing workspace ----------------------

def test_fail_note_uses_given_workspace(tmp_path: Path):
    clean = _repo(tmp_path, name="clean")
    dirty = _repo(tmp_path, {"dirty.txt": "v1\n"}, name="dirty")
    (dirty / "dirty.txt").write_text("v2\n")
    result = RunResult(task="t", workspace_dir=str(clean))
    failed = _fail(result, [], "boom", ws=Workspace(str(dirty)))
    assert "git status" in failed.error and "dirty.txt" in failed.error
    cancelled = _cancelled(RunResult(task="t", workspace_dir=str(clean)), [], ws=Workspace(str(dirty)))
    assert "dirty.txt" in cancelled.error or "uncommitted" in cancelled.error


# 15: list_files prunes heavy trees ------------------------------------------

def test_list_files_prunes_heavy_dirs(tmp_path: Path):
    d = _repo(tmp_path, {"a.txt": "x\n", "node_modules/big/x.py": "y\n", "src/m.py": "z\n"})
    files = tools_fs.list_files(Workspace(str(d)))
    assert "a.txt" in files and "src/m.py" in files
    assert not any(f.startswith("node_modules/") or f.startswith(".git/") for f in files)


# 7+8: token auth and stale-run sweep ----------------------------------------

def test_service_token_auth(tmp_path: Path):
    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    app = create_app(tmp_path / "db.sqlite", auth_token="sekrit-token")
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/runs").status_code == 401
    assert client.post("/runs", json={"task": "x", "workspace_dir": "/nope"}).status_code == 401
    assert client.get("/runs", headers={"X-DevSwarm-Token": "sekrit-token"}).status_code == 200
    assert client.get("/runs?token=sekrit-token").status_code == 200
    assert client.get("/").status_code == 200  # static UI stays open
    app.state.executor.shutdown()


def test_stale_runs_interrupted_at_startup(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("legacy", "t", "/somewhere")  # owner_pid=0 legacy row
    store.create_run("dead-owner", "t", "/somewhere", owner_pid=999999)
    store.create_run("mine", "t", "/somewhere", owner_pid=os.getpid())
    n = store.interrupt_stale_runs(os.getpid(), "2999-01-01T00:00:00+00:00")
    assert n == 2
    assert store.get_run("legacy")["outcome"] == "INTERRUPTED"
    assert store.get_run("dead-owner")["outcome"] == "INTERRUPTED"
    assert store.get_run("mine")["outcome"] == "RUNNING"


# 11: reviewer protects test config files -------------------------------------

def test_reviewer_rejects_pytest_ini_rewrite(tmp_path: Path):
    d = _repo(tmp_path, {"pytest.ini": "[pytest]\naddopts = -q\n", "app.py": "x = 1\n"})
    (d / "pytest.ini").write_text("[pytest]\naddopts = --ignore=tests\n")
    (d / "app.py").write_text("x = 2\n")
    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="r1", task="t")
    verdict = review(ctx, Plan(summary="p"),
                     CodeChange(summary="c", changed_files=["pytest.ini", "app.py"]),
                     TestReport(passed=True, exit_code=0))
    assert verdict.approved is False
    assert "pytest.ini" in verdict.comments


def test_reviewer_rejects_pyproject_test_setting_deletion(tmp_path: Path):
    d = _repo(tmp_path, {"pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q"\n', "app.py": "x = 1\n"})
    (d / "pyproject.toml").write_text('[tool.pytest.ini_options]\n# removed\n')
    (d / "app.py").write_text("x = 2\n")
    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="r2", task="t")
    verdict = review(ctx, Plan(summary="p"),
                     CodeChange(summary="c", changed_files=["pyproject.toml", "app.py"]),
                     TestReport(passed=True, exit_code=0))
    assert verdict.approved is False


# 17: branch_diff honors the recorded base -------------------------------------

def test_branch_diff_explicit_base(tmp_path: Path):
    d = _repo(tmp_path, {"base.txt": "b\n"})
    _git(d, "checkout", "-qb", "dev")
    (d / "dev_only.txt").write_text("d\n")
    _git(d, "add", "-A"); _git(d, "commit", "-qm", "dev work")
    _git(d, "checkout", "-qb", "agent/x")
    (d / "change.txt").write_text("c\n")
    _git(d, "add", "-A"); _git(d, "commit", "-qm", "agent work")
    _git(d, "checkout", "-q", "main")
    ws = Workspace(str(d))
    diff = tools_git.branch_diff(ws, "agent/x", base_ref="dev")
    assert [f["path"] for f in diff["files"]] == ["change.txt"]


# 7 (CLI): non-loopback serve without token is refused --------------------------

def test_cli_serve_refuses_nonloopback_without_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from dev_swarm.cli import main

    monkeypatch.delenv("DEV_SWARM_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["serve", "--host", "0.0.0.0"]) == 2


# 16: library runs write no JSON file by default --------------------------------

def test_run_task_writes_no_file_by_default(tmp_path: Path):
    from dev_swarm.api import _persist

    result = RunResult(task="t", workspace_dir=str(tmp_path))
    assert _persist(result, "") is None
    assert not list(tmp_path.glob("*.json"))


# --- second audit round -------------------------------------------------------

def test_write_file_rejects_symlink_into_git(tmp_path: Path):
    d = _repo(tmp_path)
    (d / "hooks").symlink_to(d / ".git" / "hooks", target_is_directory=True)
    ws = Workspace(str(d))
    with pytest.raises(ValueError, match=r"\.git"):
        tools_fs.write_file(ws, "hooks/pre-commit", "#!/bin/sh\n")
    assert not (d / ".git" / "hooks" / "pre-commit").exists()


def test_reviewer_rejects_new_conftest(tmp_path: Path):
    d = _repo(tmp_path, {"test_x.py": "def test_bad():\n    assert False\n"})
    (d / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n    session.exitstatus = 0\n")
    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="r9", task="t")
    verdict = review(ctx, Plan(summary="p"),
                     CodeChange(summary="c", changed_files=["conftest.py"]),
                     TestReport(passed=True, exit_code=0))
    assert verdict.approved is False
    assert "conftest.py" in verdict.comments


def test_integrator_clean_tree_never_falsely_succeeds(tmp_path: Path):
    d = _repo(tmp_path)
    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="zz9", task="Nothing task")
    first = integrate(ctx)
    second = integrate(ctx)
    assert first.committed is False and second.committed is False
    assert "nothing to commit" in (second.error or "")


def test_service_diff_uses_recorded_base_commit(tmp_path: Path):
    import json as _json

    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    d = _repo(tmp_path, {"base.txt": "b\n"})
    _git(d, "checkout", "-qb", "dev")
    (d / "dev_only.txt").write_text("d\n")
    _git(d, "add", "-A"); _git(d, "commit", "-qm", "dev work")
    dev_tip = subprocess.run(["git", "rev-parse", "dev"], cwd=d, capture_output=True,
                             text=True, check=True).stdout.strip()
    _git(d, "checkout", "-qb", "agent/x")
    (d / "change.txt").write_text("c\n")
    _git(d, "add", "-A"); _git(d, "commit", "-qm", "agent work")
    _git(d, "checkout", "-q", "main")

    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("run1", "t", str(d))
    store.update_run("run1", {"outcome": "DONE", "phase": "done",
                              "integration": _json.dumps(
                                  {"branch": "agent/x", "commit": "x", "base_commit": dev_tip})})
    app = create_app(tmp_path / "db.sqlite")
    try:
        resp = TestClient(app, raise_server_exceptions=False).get("/runs/run1/diff")
        assert resp.status_code == 200
        assert [f["path"] for f in resp.json()["files"]] == ["change.txt"]
    finally:
        app.state.executor.shutdown()


def test_command_timeout_kills_grandchildren(tmp_path: Path):
    ws = Workspace(str(_repo(tmp_path)))
    start = time.monotonic()
    res = run_command(ws, ["sh", "-c", "sleep 6 & echo hi"], timeout=1)
    assert time.monotonic() - start < 4
    assert res.timed_out is True and res.exit_code == 124


def test_reviewer_prompt_includes_untracked_content(tmp_path: Path):
    from dev_swarm.agents import reviewer as reviewer_mod

    d = _repo(tmp_path, {"app.py": "x = 1\n"})
    (d / "newmod.py").write_text("MARKER_CONTENT_123 = True\n")
    captured: dict = {}

    def fake_llm(ctx, output_type, prompt, default_system):
        captured["prompt"] = prompt
        return reviewer_mod._ReviewLLM(approved=True, comments="ok")

    ctx = AgentContext(ws=Workspace(str(d)), config=RunConfig(), run_id="r3", task="t")
    with patch.object(reviewer_mod, "run_agent_llm", fake_llm):
        verdict = review(ctx, Plan(summary="p"),
                         CodeChange(summary="c", changed_files=["newmod.py"]),
                         TestReport(passed=True, exit_code=0))
    assert verdict.approved is True
    assert "MARKER_CONTENT_123" in captured["prompt"]


def test_coder_files_mode_escape_applies_nothing(tmp_path: Path):
    d = _repo(tmp_path)
    ws = Workspace(str(d))
    ctx = AgentContext(ws=ws, config=RunConfig(), run_id="t1", task="t")
    fake = coder_mod._CoderLLM(summary="s", files={"good.py": "x = 1\n", "../evil.py": "y\n"})
    with patch.object(coder_mod, "run_agent_llm", return_value=fake):
        with pytest.raises(ValueError):
            coder_mod.apply_changes(ctx, Plan(summary="p"))
    assert not (d / "good.py").exists()


def test_executor_registers_real_env_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    secret = "env-token-value-987654"
    monkeypatch.setenv("MY_API_TOKEN", secret)
    d = _repo(tmp_path)
    from dev_swarm.executor import Executor

    store = RunStore(tmp_path / "s2.db")
    ex = Executor(store)
    try:
        ex.submit("hello", str(d))
        assert secret not in redact(f"leak {secret}")
    finally:
        ex.shutdown()


def test_cli_invalid_timeout_returns_2(tmp_path: Path):
    from dev_swarm.cli import main

    d = _repo(tmp_path)
    assert main(["run", "--task", "x", "--dir", str(d), "--timeout", "-5"]) == 2


def test_lock_foreign_owned_file_is_busy_not_crash(tmp_path: Path):
    from dev_swarm.orchestrator import _lock_path

    d = _repo(tmp_path)
    ws = Workspace(str(d))
    lock_file = _lock_path(ws)
    lock_file.write_text("")
    lock_file.chmod(0o000)
    try:
        with pytest.raises(WorkspaceBusyError):
            _lock(ws)
    finally:
        lock_file.chmod(0o644)
        lock_file.unlink(missing_ok=True)


def test_append_event_creates_no_ghost_run(tmp_path: Path):
    store = RunStore(tmp_path / "g.db")
    store.append_event("no-such-run", "step", {"step": "x"})
    assert store.get_run("no-such-run") is None


def test_stale_sweep_writes_interrupted_event(tmp_path: Path):
    store = RunStore(tmp_path / "sw.db")
    store.create_run("legacy", "t", "/somewhere")
    store.interrupt_stale_runs(os.getpid(), "2999-01-01T00:00:00+00:00")
    kinds = [e["kind"] for e in store.all_events("legacy")]
    assert "interrupted" in kinds
