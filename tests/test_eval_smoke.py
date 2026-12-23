"""Eval smoke suite: scripted-model end-to-end scenarios + opt-in live run.

Deterministic scenarios drive the REAL pipeline (tools, patch application,
tester, reviewer, integrator) with a scripted FunctionModel standing in
for the LLM. The live scenario runs only with DEV_SWARM_EVAL_LIVE=1.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from dev_swarm.agents import coder as coder_mod
from dev_swarm.config import load_pipeline
from dev_swarm.models import CodeChange, IntegrationResult, Plan, ReviewVerdict, RunConfig
from dev_swarm.observability import attach_event_store
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.store import RunStore

PIPELINE = """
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
name = "tester"
role = "tester"

[[agents]]
name = "reviewer"
role = "reviewer"

[[agents]]
name = "integrator"
role = "integrator"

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
argv = ["python3", "-m", "pytest", "-q"]
on_fail = "retry_step"
retry_from = "implement"

[[steps]]
name = "review"
uses = "agent.reviewer"

[[steps]]
name = "integrate"
uses = "agent.integrator"
gate_if = 'risk != "low"'

[done_when]
plan = true
tests_passed = true
approved = true
committed = true
"""


def _repo(tmp_path: Path, pipeline: str = PIPELINE, name: str = "eval") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "app.py").write_text("def mul(a, b):\n    return a + b\n")
    (d / "test_app.py").write_text("from app import mul\n\n\ndef test_mul():\n    assert mul(3, 7) == 21\n")
    (d / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n")
    (d / "pipe.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def test_eval_bugfix_coder_reads_then_patches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Scripted coder: read_file tool -> prompted JSON patch -> real pipeline to DONE + auto-merge."""
    from pydantic_ai import Agent, PromptedOutput
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    from dev_swarm.agent_tools import build_read_toolset
    from dev_swarm.workspace import Workspace

    d = _repo(tmp_path)

    def handler(messages, info):
        for part in getattr(messages[-1], "parts", []):
            if isinstance(part, ToolReturnPart):
                assert "return a + b" in str(part.content)
                payload = {"summary": "fix mul",
                           "edits": [{"path": "app.py", "find": "return a + b",
                                      "replace": "return a * b"}]}
                return ModelResponse(parts=[TextPart(json.dumps(payload))])
        return ModelResponse(parts=[ToolCallPart("read_file", {"path": "app.py"})])

    def fake_run_agent_llm(ctx, output_type, prompt, default_system):
        agent = Agent(FunctionModel(handler), output_type=PromptedOutput(output_type),
                      toolsets=[build_read_toolset()], deps_type=Workspace)
        return agent.run_sync(prompt, deps=ctx.ws).output

    monkeypatch.setattr(coder_mod, "run_agent_llm", fake_run_agent_llm)
    roles = Roles(
        plan=lambda ctx: Plan(summary="fix mul", kind="bugfix"),
        review=lambda ctx, plan, change, report: ReviewVerdict(
            approved=True, comments="ok", risk="low"),
        # code/tester/integrator: real implementations
    )
    result = run_pipeline("Fix mul(3,7)", str(d), RunConfig(),
                          load_pipeline(d / "pipe.toml"), roles=roles)
    assert result.outcome == "DONE", result.error
    assert (d / "app.py").read_text().strip() == "def mul(a, b):\n    return a * b"
    assert result.integration and result.integration.merged is True


def test_eval_risk_gate_event_ordering(tmp_path: Path):
    d = _repo(tmp_path, name="evalgate")
    store = RunStore(tmp_path / "gate.db")
    attach_event_store(store)

    def code(ctx, plan, fb):
        (ctx.ws.root / "app.py").write_text("def mul(a, b):\n    return a * b\n")
        return CodeChange(summary="c", changed_files=["app.py"])

    roles = Roles(
        plan=lambda ctx: Plan(summary="p", kind="bugfix"),
        code=code,
        review=lambda ctx, plan, change, report: ReviewVerdict(
            approved=True, comments="ok", risk="high", risk_reason="touches core math"),
        integrate=lambda ctx: IntegrationResult(committed=True, branch="agent/x", commit="abc"),
    )
    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(d / "pipe.toml"),
                          roles=roles, approval_waiter=lambda rid, step: "approve")
    assert result.outcome == "DONE", result.error
    kinds = [e["kind"] for e in store.all_events(result.run_id)]
    order = [kinds.index(k) for k in
             ("classified", "risk_assessed", "approval_requested", "approval_granted")]
    assert order == sorted(order)


def test_eval_memory_recall_visible_to_planner(tmp_path: Path):
    from dev_swarm.executor import Executor
    from dev_swarm.memory import build_digest

    d = _repo(tmp_path, name="evalmem")
    store = RunStore(tmp_path / "mem.db")
    store.add_memory(str(d.resolve()), "parser must handle CRLF endings", ["parser"], "old-run")
    captured: dict = {}

    def plan(ctx):
        captured["digest"] = ctx.memory_digest
        return Plan(summary="p")

    plan_only = Path(d / "pipe.toml")
    plan_only.write_text("""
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
""")
    ex = Executor(store, pipeline=load_pipeline(plan_only))
    try:
        # Executor builds the digest at submit from the store (task-aware recall)
        run_id = ex.submit("fix the parser CRLF bug", str(d),
                           roles=Roles(plan=plan))
        deadline = time.time() + 60
        while time.time() < deadline:
            row = store.get_run(run_id)
            if row and row["outcome"] not in ("RUNNING", "QUEUED"):
                break
            time.sleep(0.2)
        assert row and row["outcome"] == "DONE", row
    finally:
        ex.shutdown()
    assert "CRLF" in captured["digest"]
    # and build_digest alone recalls the same entry for a matching task
    assert "CRLF" in build_digest(store, str(d), task="parser CRLF handling")


@pytest.mark.skipif(os.environ.get("DEV_SWARM_EVAL_LIVE") != "1",
                    reason="live eval is opt-in: set DEV_SWARM_EVAL_LIVE=1")
def test_eval_live_model_bugfix(tmp_path: Path):
    from dev_swarm.dotenv import parse_env_file

    env_file = os.environ.get("DEV_SWARM_EVAL_ENV_FILE",
                              "/home/treere/Documents/programming/tetris2/.env")
    if Path(env_file).is_file():
        os.environ.update(parse_env_file(env_file))
    pipeline = PIPELINE.replace('role = "planner"', 'role = "planner"\nmodel = "custom:muse-ember-1.1"')
    pipeline = pipeline.replace('role = "coder"', 'role = "coder"\nmodel = "custom:muse-ember-1.1"')
    pipeline = pipeline.replace('role = "reviewer"', 'role = "reviewer"\nmodel = "custom:muse-ember-1.1"')
    d = _repo(tmp_path, pipeline=pipeline, name="evallive")
    result = run_pipeline("Fix mul(3,7) which returns 10 instead of 21", str(d),
                          RunConfig(), load_pipeline(d / "pipe.toml"))
    assert result.outcome == "DONE", result.error
    assert "return a * b" in (d / "app.py").read_text()
