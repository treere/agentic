"""Run memory: digest builder + injection discipline."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dev_swarm.config import load_pipeline
from dev_swarm.memory import DIGEST_BUDGET, build_digest, digest_from_db
from dev_swarm.models import CodeChange, Plan, ReviewVerdict, RunConfig, TestReport
from dev_swarm.orchestrator import Roles, run_orchestration
from dev_swarm.store import RunStore

WS = "/home/treere/Documents/programming/tetris2"


def seed(store: RunStore, rid: str, ws: str, outcome: str, task: str,
         error: str = "", review: dict | None = None, created: str = "2026-01-01T00:00:00+00:00") -> None:
    store.create_run(rid, task, ws)
    fields: dict = {"outcome": outcome, "phase": "done" if outcome == "DONE" else "failed",
                    "created_at": created, "finished_at": created, "error": error}
    if review is not None:
        import json

        fields["review"] = json.dumps(review)
    store.update_run(rid, fields)


def test_digest_content_budget_and_redaction(tmp_path: Path):
    st = RunStore(tmp_path / "m.db")
    for i in range(7):
        seed(st, f"r{i}", WS, "FAILED" if i % 2 else "DONE", f"task number {i}",
             error=f"boom-{i} api_key=sk-secretvalue{i}",
             created=f"2026-01-0{i + 1}T00:00:00+00:00")
    seed(st, "other", "/elsewhere/proj", "DONE", "unrelated task")
    d = build_digest(st, WS)
    assert d
    assert len(d) <= DIGEST_BUDGET
    assert "sk-secretvalue" not in d and "***REDACTED***" in d
    # newest first, limit 5 of 7
    assert d.index("task number 6") < d.index("task number 5")
    assert "task number 0" not in d and "task number 1" not in d
    assert "unrelated" not in d
    assert build_digest(st, "/never/seen") == ""
    assert digest_from_db(tmp_path / "missing.db", WS) == ""


def test_empty_history_leaves_prompts_unchanged(tmp_path: Path):
    from dev_swarm.agents import planner as planner_mod

    seen: dict = {}

    def fake_run(ctx, output_type, prompt, default):
        seen["prompt"] = prompt
        return None

    orig = planner_mod.run_agent_llm
    planner_mod.run_agent_llm = fake_run  # type: ignore[assignment]
    try:
        from types import SimpleNamespace

        ctx = SimpleNamespace(task="do it", run_id="rx", ws=SimpleNamespace(root=tmp_path), config=RunConfig(), memory_digest="")
        plan = planner_mod.make_plan(ctx)  # ws lacks list_files behaviour -> guarded
    finally:
        planner_mod.run_agent_llm = orig  # type: ignore[assignment]
    assert "Recent project history" not in seen["prompt"]
    assert plan.summary == "do it"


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


PIPELINE = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[agents]]
name = "tester"
role = "tester"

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

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
"""


def test_memory_in_brief_stable_across_retries(git_repo: Path, tmp_path: Path):
    cfg = tmp_path / "p.toml"
    cfg.write_text(PIPELINE)
    briefs: list[str] = []
    calls = {"test": 0}

    def code(ctx, plan, fb):
        briefs.append(fb)
        return CodeChange(summary="c", changed_files=[])

    def test(_ctx):
        calls["test"] += 1
        if calls["test"] == 1:
            return TestReport(passed=False, error="first red")
        return TestReport(passed=True, command="pytest", exit_code=0)

    roles = Roles(plan=lambda ctx: Plan(summary="s"), code=code, test=test)
    res = run_orchestration("t", str(git_repo), RunConfig(max_iterations=3), roles=roles,
                            pipeline=load_pipeline(cfg),
                            memory_digest="- 2026-01-01 FAILED task='earlier' | HIST-MARKER boom")
    assert res.outcome == "DONE", res.error
    assert len(briefs) == 2
    assert "HIST-MARKER" in briefs[0] and "HIST-MARKER" in briefs[1]
    def hist_section(b: str) -> str:
        return next(s for s in b.split("\n\n") if s.startswith("Project history"))
    assert hist_section(briefs[0]) == hist_section(briefs[1])  # digest immutable across retries


def test_reviewer_prompt_excludes_digest(git_repo: Path):
    import dev_swarm.agents.reviewer as rev_mod
    from types import SimpleNamespace

    seen: dict = {}

    def fake_run(ctx, output_type, prompt, default):
        seen["prompt"] = prompt
        return None

    orig = rev_mod.run_agent_llm
    rev_mod.run_agent_llm = fake_run  # type: ignore[assignment]
    try:
        from dev_swarm.workspace import Workspace

        ctx = SimpleNamespace(ws=Workspace(git_repo), config=RunConfig(), run_id="r", task="t",
                              memory_digest="- HIST-MARKER-SHOULD-NOT-APPEAR", extra_context="")
        v = rev_mod.review(ctx, Plan(summary="s"), CodeChange(summary="c", changed_files=["x.py"]),
                           TestReport(passed=True, command="pytest", exit_code=0))
    finally:
        rev_mod.run_agent_llm = orig  # type: ignore[assignment]
    assert "HIST-MARKER-SHOULD-NOT-APPEAR" not in seen["prompt"]
    assert isinstance(v, ReviewVerdict)
