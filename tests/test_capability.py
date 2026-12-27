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
