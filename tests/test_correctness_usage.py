"""Correctness fixes + token accounting/budget."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from dev_swarm import dotenv as dotenv_mod
from dev_swarm.agents.base import try_llm
from dev_swarm.cli import main as cli_main
from dev_swarm.config import load_pipeline
from dev_swarm.models import CodeChange, Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_orchestration
from dev_swarm.store import RunStore

MIN_PLAN = """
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


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def write_cfg(tmp_path: Path, body: str = MIN_PLAN, name: str = "p.toml") -> str:
    p = tmp_path / name
    p.write_text(body)
    return str(p)


def test_finished_at_is_real(git_repo: Path, tmp_path: Path):
    from datetime import datetime, timezone

    before = datetime.now(timezone.utc).isoformat()
    roles = Roles(plan=lambda ctx: Plan(summary="s"))
    res = run_orchestration("t", str(git_repo), RunConfig(), roles=roles,
                            pipeline=load_pipeline(write_cfg(tmp_path)))
    assert res.outcome == "DONE"
    assert res.finished_at > before  # stamped at exit, not construction


def test_scoped_env_isolates_workspaces(tmp_path: Path, monkeypatch):
    ws1, ws2 = tmp_path / "w1", tmp_path / "w2"
    for ws, val in ((ws1, "one"), (ws2, "two")):
        ws.mkdir()
        (ws / ".env").write_text(f"SHARED={val}\nONLY_{val.upper()}=x\nKEEP=from-file\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SHARED", raising=False)
    monkeypatch.delenv("ONLY_ONE", raising=False)
    monkeypatch.delenv("ONLY_TWO", raising=False)
    monkeypatch.setenv("KEEP", "real-env")

    with dotenv_mod.scoped_env(dotenv_mod.snapshot_env(None, str(ws1))):
        assert dotenv_mod.env_get("SHARED") == "one"
        assert dotenv_mod.env_get("KEEP") == "real-env"  # real env wins per-key
    assert dotenv_mod.env_get("SHARED") is None  # restored: nothing leaked
    assert "SHARED" not in __import__("os").environ
    with dotenv_mod.scoped_env(dotenv_mod.snapshot_env(None, str(ws2))):
        assert dotenv_mod.env_get("SHARED") == "two"
    assert dotenv_mod.env_get("SHARED") is None


def test_try_llm_records_usage(monkeypatch):
    from pydantic import BaseModel

    class R(BaseModel):
        answer: str

    class FakeAgent:
        def run_sync(self, prompt, **kwargs):
            return SimpleNamespace(output=R(answer="OK"),
                                   usage=SimpleNamespace(input_tokens=11, output_tokens=7))

    monkeypatch.setattr("dev_swarm.llm.build_agent", lambda *a, **k: FakeAgent())
    sink: list = []
    out = try_llm(R, "sys", "hi", "openai:gpt-x", usage_sink=sink)
    assert out == R(answer="OK")
    assert sink == [(11, 7)]


def test_budget_stop_releases_lock_and_skips_next_steps(git_repo: Path, tmp_path: Path):
    cfg = write_cfg(tmp_path, MIN_PLAN.replace('name = "plan"', 'name = "plan"\nuses = "agent.planner"'), "b.toml")
    # plan + implement pipeline where the coder burns tokens
    body = """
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
on_fail = "retry_step"
retry_from = "implement"

[[steps]]
name = "never"
uses = "fail"
message = "should not reach here"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""
    cfg_path = write_cfg(tmp_path, body, "budget.toml")
    called = {"test": False}

    def code(ctx, plan, fb):
        ctx.token_usage.append((100, 50))
        return CodeChange(summary="c", changed_files=[])

    roles = Roles(plan=lambda ctx: Plan(summary="s"), code=code)
    res = run_orchestration("t", str(git_repo), RunConfig(max_tokens=10), roles=roles,
                            pipeline=load_pipeline(cfg_path))
    assert res.outcome == "FAILED"
    assert "token budget exceeded" in res.error
    assert "never" not in res.phase_history
    assert res.finished_at  # stamped on budget exit too
    # lock released: a second run on the same workspace proceeds
    res2 = run_orchestration("t2", str(git_repo), RunConfig(), roles=Roles(plan=lambda ctx: Plan(summary="s")),
                             pipeline=load_pipeline(write_cfg(tmp_path, MIN_PLAN, "ok.toml")))
    assert res2.outcome == "DONE"


def test_stats_token_math(tmp_path: Path, capsys):
    db = tmp_path / "u.db"
    st = RunStore(db)
    st.create_run("r1", "t", "/w/one")
    st.update_run("r1", {"outcome": "DONE", "phase": "done", "iterations": 1,
                         "created_at": "2026-01-01T00:00:00+00:00",
                         "finished_at": "2026-01-01T01:00:00+00:00"})
    st.append_event("r1", "step", {"step": "implement", "ok": True, "model": "m1",
                                   "tokens_in": 100, "tokens_out": 40})
    st.append_event("r1", "step", {"step": "review", "ok": True, "model": "m2",
                                   "tokens_in": 10, "tokens_out": 5})
    st.append_event("r1", "step", {"step": "plan", "ok": True, "model": "heuristic"})
    assert cli_main(["stats", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "tokens: in=110 out=45" in out
    assert "m1=140" in out and "m2=15" in out
    assert "/w/one" in out
    assert "avg duration: 3600s" in out  # real finished_at math on fixture


def test_startup_cwd_env_does_not_outrank_workspace_env(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("SHARED=home\n")
    monkeypatch.delenv("SHARED", raising=False)
    try:
        dotenv_mod.ensure_env(None, None)  # service-startup style load of cwd .env
        assert dotenv_mod.os.environ["SHARED"] == "home"
        ws = tmp_path / "proj"
        ws.mkdir()
        (ws / ".env").write_text("SHARED=proj\n")
        snap = dotenv_mod.snapshot_env(None, str(ws))
        assert snap["SHARED"] == "proj"  # workspace wins over the startup-loaded cwd value
        with dotenv_mod.scoped_env(snap):
            assert dotenv_mod.env_get("SHARED") == "proj"
    finally:
        dotenv_mod._STARTUP_FILE_KEYS.discard("SHARED")  # noqa: SLF001


def test_command_step_inherits_scoped_env(tmp_path: Path):
    import sys

    from dev_swarm.tools_cmd import run_command
    from dev_swarm.workspace import Workspace

    with dotenv_mod.scoped_env({"ONLY_SCOPED": "scoped-val"}):
        res = run_command(Workspace(str(tmp_path)),
                          [sys.executable, "-c", "import os; print(os.environ.get('ONLY_SCOPED', 'MISSING'))"])
    assert res.exit_code == 0 and "scoped-val" in res.stdout
