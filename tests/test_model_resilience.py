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


def test_request_limit_defaults_disabled_and_configurable(monkeypatch):
    from types import SimpleNamespace

    import dev_swarm.agents.base as base_mod
    from dev_swarm.agents.base import run_agent_llm

    captured: dict = {}

    def fake_try_llm(output_type, system, prompt, model, **kwargs):
        captured.update(kwargs)
        return None

    monkeypatch.setattr(base_mod, "try_llm", fake_try_llm)
    ctx = SimpleNamespace(
        config=SimpleNamespace(model="test", max_tokens=0, tool_calls_limit=100),
        agent_def=None, token_usage=[], runtime_warnings=[],
        message_history=[], cancel=None, run_id="r", mcp_servers={}, ws=None)
    run_agent_llm(ctx, dict, "hi", "sys")
    assert captured["usage_limits"].request_limit is None  # SDK default 50 explicitly off

    ctx.config.request_limit = 9
    run_agent_llm(ctx, dict, "hi", "sys")
    assert captured["usage_limits"].request_limit == 9


def test_tool_loop_beyond_50_responses_not_truncated(tmp_path):
    from pydantic_ai import UsageLimits
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
    from pydantic_ai.models.function import FunctionModel

    from dev_swarm.agent_tools import build_read_toolset
    from dev_swarm.llm import build_agent
    from dev_swarm.workspace import Workspace

    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / "a").write_text("hello\n")
    calls = {"n": 0}

    def handler(messages, info):
        calls["n"] += 1
        if calls["n"] > 60:
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart("read_file", {"path": "a"})])

    agent = build_agent(str, "sys", FunctionModel(handler),
                        toolsets=[build_read_toolset()], deps_type=Workspace)
    result = agent.run_sync("loop", deps=Workspace(str(ws_dir)),
                            usage_limits=UsageLimits(request_limit=None, tool_calls_limit=200))
    assert result.output == "done"
    assert calls["n"] > 50


def test_service_forwards_usage_limits_to_run_config(tmp_path, monkeypatch):
    """POST /runs must forward tool_calls_limit/request_limit into RunConfig (regression)."""
    import subprocess

    from fastapi.testclient import TestClient

    from dev_swarm.service import create_app

    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "f.txt").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)

    app = create_app(tmp_path / "svc.db")
    captured: dict = {}
    real_submit = app.state.executor.submit

    def fake_submit(task, workspace, config=None, **kwargs):
        captured["config"] = config
        return real_submit(task, workspace, config, **kwargs)

    monkeypatch.setattr(app.state.executor, "submit", fake_submit)
    client = TestClient(app, raise_server_exceptions=False)
    try:
        resp = client.post("/runs", json={
            "task": "limits check", "workspace_dir": str(repo),
            "tool_calls_limit": 400, "request_limit": 9})
        assert resp.status_code == 202
        assert captured["config"].tool_calls_limit == 400
        assert captured["config"].request_limit == 9
    finally:
        app.state.executor.shutdown()
