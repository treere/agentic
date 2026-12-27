"""Model resilience: retry/fallback capabilities + usage limits on real calls."""

from __future__ import annotations

from pydantic_ai import UsageLimits

from dev_swarm.agents.base import try_llm
from dev_swarm.llm import build_agent


def _capability_names(agent) -> list[str]:
    caps = agent._root_capability.capabilities  # noqa: SLF001 - test introspection
    return [type(c).__name__ for c in caps]


def test_retry_capability_always_attached():
    agent = build_agent(dict, "s", "test")
    assert "RetryOnModelErrors" in _capability_names(agent)
    assert "ModelFallback" not in _capability_names(agent)


def test_fallback_capability_when_configured():
    agent = build_agent(dict, "s", "test", fallback_model="test")
    assert "ModelFallback" in _capability_names(agent)
    assert "RetryOnModelErrors" in _capability_names(agent)


def test_usage_limit_breach_is_not_silent_success():
    # total_tokens_limit=1: even the trivial TestModel call exceeds it.
    # Breaches propagate as UsageLimitExceeded (orchestrator fast-fails);
    # they must never degrade to a silent heuristic fallback.
    from pydantic_ai import UsageLimitExceeded

    try:
        try_llm(dict, "sys", "hi", "test",
                usage_limits=UsageLimits(total_tokens_limit=1))
        raised = False
    except UsageLimitExceeded:
        raised = True
    assert raised


def test_usage_limits_pass_through_normal_call():
    sink: list = []
    out = try_llm(dict, "sys", "hi", "test", usage_sink=sink,
                  usage_limits=UsageLimits(total_tokens_limit=100000, tool_calls_limit=100))
    assert out is not None
    assert sink and sink[0][0] >= 0


def test_tool_calls_limit_configurable(monkeypatch):
    from types import SimpleNamespace

    import dev_swarm.agents.base as base_mod
    from dev_swarm.agents.base import run_agent_llm

    captured: dict = {}

    def fake_try_llm(output_type, system, prompt, model, **kwargs):
        captured.update(kwargs)
        return None

    monkeypatch.setattr(base_mod, "try_llm", fake_try_llm)
    ctx = SimpleNamespace(
        config=SimpleNamespace(model="test", max_tokens=5000, tool_calls_limit=7),
        agent_def=None, token_usage=[], runtime_warnings=[],
        message_history=[], cancel=None, run_id="r", mcp_servers={}, ws=None)
    run_agent_llm(ctx, dict, "hi", "sys")
    assert captured["usage_limits"].tool_calls_limit == 7
    assert captured["usage_limits"].total_tokens_limit == 5000

    ctx.config.tool_calls_limit = 0
    run_agent_llm(ctx, dict, "hi", "sys")
    assert captured["usage_limits"].tool_calls_limit is None  # 0 = unlimited


def test_service_rejects_negative_tool_calls_limit():
    import pytest
    from pydantic import ValidationError

    from dev_swarm.service import SubmitRequest

    with pytest.raises(ValidationError):
        SubmitRequest(task="t", workspace_dir="/tmp", tool_calls_limit=-1)
    assert SubmitRequest(task="t", workspace_dir="/tmp").tool_calls_limit == 100
