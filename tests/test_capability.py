"""DevSwarmCapability: toolset attach, caps assembly, shared harvest()."""

from __future__ import annotations

from types import SimpleNamespace

from pydantic_ai import FunctionToolset
from pydantic_ai.capabilities import ProcessEventStream, RetryOnModelErrors
from pydantic_ai.models.test import TestModel

from dev_swarm import observability
from dev_swarm.capability import DevSwarmCapability
from dev_swarm.llm import build_agent, harvest


def hi() -> str:
    """Say hi."""
    return "hi!"


def test_capability_toolset_attaches_to_agent():
    cap = DevSwarmCapability(toolset=FunctionToolset([hi]), run_id="r1")
    agent = build_agent(str, "sys", "test", capabilities=cap.caps())
    result = agent.run_sync("hello")
    names = [getattr(p, "tool_name", None)
             for m in result.all_messages() for p in getattr(m, "parts", [])]
    assert "hi" in names


def test_caps_include_resilience_and_stream_only_with_sinks():
    cap = DevSwarmCapability(run_id="r1")
    caps = cap.caps(fallback_model="openai:gpt-4o-mini")
    assert caps[0] is cap
    assert any(isinstance(c, RetryOnModelErrors) for c in caps)
    observability.add_event_sink(lambda rid, kind, payload: None)
    caps2 = cap.caps()
    assert any(isinstance(c, ProcessEventStream) for c in caps2)


def test_harvest_copies_history_and_usage():
    result = SimpleNamespace(
        all_messages=lambda: ["m1", "m2"],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5))
    hist: list = ["old"]
    usage: list = []
    harvest(result, hist, usage)
    assert hist == ["m1", "m2"]
    assert usage == [(10, 5)]
    harvest(SimpleNamespace(), hist, usage)  # no messages/usage: no-op, no crash
    assert hist == ["m1", "m2"]


def read_file() -> str:
    """Read a file."""
    return "contents"


def write_file() -> str:
    """Write a file."""
    return "written"


def test_prepare_filter_drops_native_outside_allowlist_keeps_foreign():
    import asyncio

    from dev_swarm.capability import NATIVE_TOOL_NAMES

    cap = DevSwarmCapability(allowed_native_tools=frozenset({"read_file", "grep"}))
    defs = [SimpleNamespace(name=n) for n in
            ["read_file", "grep", "write_file", "remember", "run_check", "gh_search"]]
    kept = asyncio.run(cap._prepare_tools_filter(None, defs))
    assert [d.name for d in kept] == ["read_file", "grep", "gh_search"]
    assert "write_file" in NATIVE_TOOL_NAMES


def test_caps_include_prepare_tools_when_allowlist_set():
    from pydantic_ai.capabilities import PrepareTools

    cap = DevSwarmCapability(allowed_native_tools=frozenset({"read_file"}))
    assert any(isinstance(c, PrepareTools) for c in cap.caps())
    assert not any(isinstance(c, PrepareTools)
                   for c in DevSwarmCapability().caps())


def test_allowlist_blocks_tool_at_model_level():
    cap = DevSwarmCapability(toolset=FunctionToolset([read_file, write_file]),
                             allowed_native_tools=frozenset({"read_file"}))
    agent = build_agent(str, "sys", "test", capabilities=cap.caps())
    result = agent.run_sync("hello")
    called = [getattr(p, "tool_name", None)
              for m in result.all_messages() for p in getattr(m, "parts", [])]
    assert "read_file" in called and "write_file" not in called


def test_reviewer_gets_readonly_toolset_via_run_agent_llm(tmp_path, monkeypatch):
    import dev_swarm.agents.base as base_mod
    from pydantic import BaseModel

    from dev_swarm.workspace import Workspace

    class R(BaseModel):
        answer: str

    seen: dict = {}
    monkeypatch.setattr(base_mod, "try_llm",
                        lambda ot, system, prompt, model, **kw: (seen.update(kw), R(answer="OK"))[1])
    ctx = base_mod.AgentContext(
        ws=Workspace(str(tmp_path)),
        config=base_mod.RunConfig(model="custom:muse-ember-9"),
        run_id="r1", task="t",
        memory_store=SimpleNamespace(add_memory=lambda *a: None),
        agent_def=SimpleNamespace(role="reviewer", tools=["read"], mcp=[],
                                  skill_docs={}, system_prompt="", model=None,
                                  fallback_model=None, native_tools="auto"),  # type: ignore[arg-type]
    )
    out = base_mod.run_agent_llm(ctx, R, "hi", "sys")
    assert out == R(answer="OK")
    cap = seen["capability"]
    assert cap is not None and cap.toolset is not None
    assert cap.allowed_native_tools == frozenset({"read_file", "list_files", "grep"})
    assert "remember" in cap.toolset.tools  # built pre-filter, removed by PrepareTools
