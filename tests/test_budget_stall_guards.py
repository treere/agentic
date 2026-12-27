"""Budget fast-fail, no-progress early stop, unlimited-budget warning."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai import UsageLimitExceeded

from dev_swarm.agents.base import try_llm
from dev_swarm.config import load_pipeline
from dev_swarm.models import CodeChange, Plan, RunConfig
from dev_swarm.observability import attach_event_store
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.store import RunStore


def _repo(tmp_path: Path, pipeline: str, files: dict[str, str] | None = None, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("one\n")
    for rel, content in (files or {}).items():
        (d / rel).write_text(content)
    (d / "pipe.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


PLAN_ONLY = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[done_when]
plan = true
tests_passed = false
approved = false
committed = false
"""

FAILING_STEP = """
[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "boom"
uses = "command"
argv = ["python3", "boom.py"]
on_fail = "retry_step"
retry = 10
retry_from = "boom"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def test_usage_limit_propagates_without_text_fallback(monkeypatch: pytest.MonkeyPatch):
    calls: dict = {}

    class FakeStructured:
        def run_sync(self, *a, **k):
            calls["structured"] = calls.get("structured", 0) + 1
            raise UsageLimitExceeded("total tokens limit exceeded")

    class FakeText:
        def run_sync(self, *a, **k):
            calls["text"] = calls.get("text", 0) + 1
            return SimpleNamespace(output='{"answer": "OK"}')

    def fake_build(output_type, system, model, **kwargs):
        return FakeText() if output_type is str else FakeStructured()

    monkeypatch.setattr("dev_swarm.llm.build_agent", fake_build)
    with pytest.raises(UsageLimitExceeded):
        try_llm(dict, "sys", "hi", "custom:budget-model", toolsets=[object()])
    assert calls.get("text", 0) == 0


def test_orchestrator_budget_fast_fail_no_retry_no_fallback(tmp_path: Path):
    pipeline = PLAN_ONLY.replace(
        '[done_when]\nplan = true',
        '[[steps]]\nname = "implement"\nuses = "agent.coder"\non_fail = "retry_step"\nretry_from = "implement"\n\n[done_when]\nplan = true')
    pipeline = pipeline.replace('name = "planner"\nrole = "planner"',
                                'name = "planner"\nrole = "planner"\n\n[[agents]]\nname = "coder"\nrole = "coder"')
    d = _repo(tmp_path, pipeline)
    calls = {"n": 0}

    def code(ctx, plan, fb):
        calls["n"] += 1
        raise UsageLimitExceeded("total tokens limit exceeded")

    roles = Roles(plan=lambda ctx: Plan(summary="p"), code=code)
    result = run_pipeline("t", str(d), RunConfig(max_tokens=100),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "FAILED"
    assert "usage limit exceeded" in result.error
    assert "total tokens limit exceeded" in result.error
    assert calls["n"] == 1  # no retries spent after a breach
    assert not (d / "AGENT_RUN.md").exists()


def test_no_progress_stops_on_identical_repeat(tmp_path: Path):
    script = (
        "open('counter.txt', 'a').write('x')\n"
        "print('boom deterministic failure')\n"
        "import sys; sys.exit(1)\n"
    )
    d = _repo(tmp_path, FAILING_STEP, files={"boom.py": script})
    roles = Roles(plan=lambda ctx: Plan(summary="p"))
    result = run_pipeline("t", str(d), RunConfig(max_iterations=10),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "FAILED"
    assert "no progress" in result.error
    assert (d / "counter.txt").read_text() == "xx"  # exactly two attempts


def test_differing_failures_use_normal_retry_budget(tmp_path: Path):
    script = (
        "n = len(open('counter.txt').read()) if __import__('pathlib').Path('counter.txt').exists() else 0\n"
        "open('counter.txt', 'a').write('x')\n"
        f"print('boom attempt %d' % (n + 1))\n"
        "import sys; sys.exit(1)\n"
    )
    d = _repo(tmp_path, FAILING_STEP, files={"boom.py": script}, name="r2")
    roles = Roles(plan=lambda ctx: Plan(summary="p"))
    result = run_pipeline("t", str(d), RunConfig(max_iterations=2),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "FAILED"
    assert "no progress" not in result.error
    assert (d / "counter.txt").read_text() == "xxx"  # initial + 2 retries


def test_no_progress_across_successful_intervening_step(tmp_path: Path):
    # boom fails -> fixer succeeds -> boom fails identically: the intervening
    # success on a DIFFERENT step must not reset the fingerprint.
    pipeline = FAILING_STEP.replace(
        'name = "boom"\nuses = "command"',
        'name = "fixer"\nuses = "command"\nargv = ["true"]\n\n[[steps]]\nname = "boom"\nuses = "command"')
    pipeline = pipeline.replace('retry_from = "boom"', 'retry_from = "fixer"')
    script = (
        "open('counter.txt', 'a').write('x')\n"
        "print('boom deterministic failure')\n"
        "import sys; sys.exit(1)\n"
    )
    d = _repo(tmp_path, pipeline, files={"boom.py": script}, name="cycle")
    roles = Roles(plan=lambda ctx: Plan(summary="p"))
    result = run_pipeline("t", str(d), RunConfig(max_iterations=10),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "FAILED"
    assert "no progress" in result.error
    assert (d / "counter.txt").read_text() == "xx"


def test_budget_warning_only_when_unlimited(tmp_path: Path):
    d = _repo(tmp_path, PLAN_ONLY, name="warn")
    store = RunStore(tmp_path / "db.sqlite")
    attach_event_store(store)
    roles = Roles(plan=lambda ctx: Plan(summary="p"))
    cfg = load_pipeline(d / "pipe.toml")

    r1 = run_pipeline("t", str(d), RunConfig(max_tokens=0), cfg, roles=roles)
    assert r1.outcome == "DONE"
    kinds1 = [e["kind"] for e in store.all_events(r1.run_id)]
    assert "budget_warning" in kinds1

    r2 = run_pipeline("t", str(d), RunConfig(max_tokens=100000), cfg, roles=roles)
    kinds2 = [e["kind"] for e in store.all_events(r2.run_id)]
    assert "budget_warning" not in kinds2
