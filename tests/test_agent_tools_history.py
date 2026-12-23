"""Native read tools, message-history continuity, cancellation bridge."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

import pytest

from dev_swarm import agent_tools
from dev_swarm.agents.base import AgentContext, try_llm
from dev_swarm.config import load_pipeline
from dev_swarm.llm import cancellation_bridge
from dev_swarm.models import CodeChange, Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.workspace import Workspace


def _ws(tmp_path: Path) -> Workspace:
    d = tmp_path / "ws"
    d.mkdir()
    (d / "f.txt").write_text("hello-marker-content\nsecond line\n")
    (d / ".git").mkdir()
    (d / ".git" / "hidden.txt").write_text("hello-marker-content in git\n")
    return Workspace(str(d))


class _Ctx:
    def __init__(self, ws: Workspace):
        self.deps = ws


def test_read_tools_bounded_and_escape_safe(tmp_path: Path):
    ws = _ws(tmp_path)
    ctx = _Ctx(ws)
    assert "hello-marker-content" in agent_tools.read_file(ctx, "f.txt")  # type: ignore[arg-type]
    from pydantic_ai import ModelRetry

    with pytest.raises(ModelRetry):
        agent_tools.read_file(ctx, "../outside.txt")  # type: ignore[arg-type]
    assert "f.txt" in agent_tools.list_files(ctx)  # type: ignore[arg-type]
    hits = agent_tools.grep(ctx, "hello-marker")  # type: ignore[arg-type]
    assert "f.txt:1:" in hits
    assert "hidden.txt" not in hits  # .git skipped
    assert agent_tools.grep(ctx, "nomatch-xyz") == "(no matches)"  # type: ignore[arg-type]
    with pytest.raises(ModelRetry, match="invalid regex"):
        agent_tools.grep(ctx, "[unterminated")  # type: ignore[arg-type]


def test_native_read_tool_end_to_end(tmp_path: Path):
    from pydantic_ai import Agent
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    ws = _ws(tmp_path)

    def handler(messages, info):
        last = messages[-1]
        parts = getattr(last, "parts", [])
        for part in parts:
            if isinstance(part, ToolReturnPart):
                return ModelResponse(parts=[TextPart(f"got:{part.content}")])
        return ModelResponse(parts=[ToolCallPart("read_file", {"path": "f.txt"})])

    agent = Agent(FunctionModel(handler), output_type=str,
                  toolsets=[agent_tools.build_read_toolset()], deps_type=Workspace)
    result = agent.run_sync("read the file", deps=ws)
    assert "hello-marker-content" in result.output


def test_try_llm_history_continuity_with_test_model():
    sink: list = []
    out1 = try_llm(dict, "sys", "first prompt", "test",
                   message_history=sink, history_sink=sink)
    assert out1 is not None
    n1 = len(sink)
    assert n1 > 0
    out2 = try_llm(dict, "sys", "second prompt", "test",
                   message_history=sink, history_sink=sink)
    assert out2 is not None
    assert len(sink) > n1  # history grew and includes the first exchange


def test_cancellation_bridge():
    assert cancellation_bridge(None).__enter__() is None
    ev = threading.Event()
    with cancellation_bridge(ev) as token:
        assert token is not None
        threading.Timer(0.05, ev.set).start()
        deadline = time.time() + 5
        while time.time() < deadline and not token.cancelled:
            time.sleep(0.02)
        assert token.cancelled


def test_run_cancelled_propagates_not_fallback(monkeypatch: pytest.MonkeyPatch):
    from pydantic_ai import RunCancelled

    class FakeAgent:
        def run_sync(self, *a, **k):
            raise RunCancelled("cancelled")

    monkeypatch.setattr("dev_swarm.llm.build_agent", lambda *a, **k: FakeAgent())
    with pytest.raises(RunCancelled):
        try_llm(dict, "sys", "hi", "openai:gpt-4o-mini")


def test_orchestrator_seeds_history_per_agent(tmp_path: Path):
    d = tmp_path / "r"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "f.txt").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    cfg = tmp_path / "pipe.toml"
    cfg.write_text("""
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"

[[steps]]
name = "plan1"
uses = "agent.planner"

[[steps]]
name = "plan2"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""")
    seen: dict[str, list] = {}

    def plan(ctx):
        seen.setdefault("plan", []).append(list(ctx.message_history))
        ctx.message_history.append("plan-marker")
        return Plan(summary="p")

    def code(ctx, plan_, feedback):
        seen["coder_history"] = list(ctx.message_history)
        return CodeChange(summary="c", changed_files=["f.txt"])

    result = run_pipeline("t", str(d), RunConfig(), load_pipeline(cfg),
                          roles=Roles(plan=plan, code=code))
    assert result.outcome == "DONE"
    assert seen["plan"][0] == []
    assert seen["plan"][1] == ["plan-marker"]  # same agent: history continued
    assert seen["coder_history"] == []  # different agent: separate history
