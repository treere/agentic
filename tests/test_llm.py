"""Custom endpoints (custom:) + .env loading."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from dev_swarm import dotenv as dotenv_mod
from dev_swarm.llm import (
    CUSTOM_PREFIXES,
    ModelConfigError,
    build_agent,
    is_custom,
    strip_prefix,
)


def test_prefix_helpers():
    assert is_custom("custom:foo")
    assert is_custom("openai-compat:foo")
    assert not is_custom("openai:gpt-4o-mini")
    assert not is_custom(None)
    assert strip_prefix("custom:foo") == "foo"
    assert strip_prefix("openai-compat:foo") == "foo"
    assert strip_prefix("openai:gpt-4o-mini") == "openai:gpt-4o-mini"
    assert CUSTOM_PREFIXES == ("custom:", "openai-compat:")


def test_dotenv_loader(tmp_path: Path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text(
        "# comment\n"
        "PLAIN=1\n"
        "QUOTED=\"a b\"\n"
        "SQUOTED='c d'\n"
        "export EXPORTED=e\n"
        "EMPTY=\n"
        "1BAD=no\n"
        "NOEQUALS\n"
    )
    for k in ("PLAIN", "QUOTED", "SQUOTED", "EXPORTED", "EMPTY"):
        monkeypatch.delenv(k, raising=False)
    assert dotenv_mod.load_dotenv_file(f) is True
    assert os.environ["PLAIN"] == "1"
    assert os.environ["QUOTED"] == "a b"
    assert os.environ["SQUOTED"] == "c d"
    assert os.environ["EXPORTED"] == "e"
    assert os.environ["EMPTY"] == ""
    assert "1BAD" not in os.environ
    assert "NOEQUALS" not in os.environ
    assert dotenv_mod.load_dotenv_file(tmp_path / "missing") is False


def test_dotenv_never_overrides_real_env(tmp_path: Path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("KEEP=from-file\n")
    monkeypatch.setenv("KEEP", "from-env")
    dotenv_mod.load_dotenv_file(f)
    assert os.environ["KEEP"] == "from-env"


def test_ensure_env_precedence(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".env").write_text("A=workspace\nB=workspace\n")
    (tmp_path / ".env").write_text("B=cwd\nC=cwd\n")
    exp = tmp_path / "explicit.env"
    exp.write_text("A=explicit\n")
    for k in ("A", "B", "C"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)
    loaded = dotenv_mod.ensure_env(str(exp), str(ws))
    assert os.environ["A"] == "explicit"  # explicit file wins
    assert os.environ["B"] == "workspace"  # workspace beats cwd
    assert os.environ["C"] == "cwd"
    assert loaded[0] == str(exp)


def test_custom_model_needs_base_url(monkeypatch):
    monkeypatch.delenv("DEV_SWARM_API_BASE", raising=False)
    with pytest.raises(ModelConfigError, match="DEV_SWARM_API_BASE"):
        build_agent(dict, "sys", "custom:anything")


def _install_fake_openai(monkeypatch, record: dict):
    openai_mod = types.ModuleType("openai")

    class FakeAsyncClient:
        def __init__(self, base_url=None, api_key=None, default_headers=None, **kwargs):
            record["client"] = {"base_url": base_url, "api_key": api_key,
                                "headers": default_headers, **kwargs}

    openai_mod.AsyncOpenAI = FakeAsyncClient
    monkeypatch.setitem(sys.modules, "openai", openai_mod)


def _install_fake_pydantic_ai(monkeypatch, record: dict):
    pyd = types.ModuleType("pydantic_ai")
    providers = types.ModuleType("pydantic_ai.providers")
    models = types.ModuleType("pydantic_ai.models")
    prov_openai = types.ModuleType("pydantic_ai.providers.openai")
    models_openai = types.ModuleType("pydantic_ai.models.openai")

    class FakeProvider:
        def __init__(self, base_url=None, api_key=None, openai_client=None):
            record["provider"] = {"base_url": base_url, "api_key": api_key,
                                  "client": openai_client is not None}

    class FakeModel:
        def __init__(self, name, provider=None):
            record["model"] = {"name": name, "provider": provider}

    class FakeAgent:
        def __init__(self, model, output_type=None, system_prompt=None, toolsets=None, **kwargs):
            record["agent"] = {"model": model, "system": system_prompt, "toolsets": toolsets,
                               "settings": kwargs.get("model_settings")}

        def run_sync(self, prompt, **kwargs):
            record["prompt"] = prompt
            return SimpleNamespace(output="out")

    pyd.Agent = FakeAgent
    prov_openai.OpenAIProvider = FakeProvider
    models_openai.OpenAIChatModel = FakeModel
    for name, mod in [("pydantic_ai", pyd),
                      ("pydantic_ai.providers", providers),
                      ("pydantic_ai.models", models),
                      ("pydantic_ai.providers.openai", prov_openai),
                      ("pydantic_ai.models.openai", models_openai)]:
        monkeypatch.setitem(sys.modules, name, mod)
    return record


def test_build_agent_custom_wires_provider(monkeypatch):
    record: dict = {}
    _install_fake_pydantic_ai(monkeypatch, record)
    _install_fake_openai(monkeypatch, record)
    monkeypatch.setenv("DEV_SWARM_API_BASE", "http://x:1/v1")
    monkeypatch.setenv("DEV_SWARM_API_KEY", "sekret")
    agent = build_agent(dict, "sys", "custom:muse-spark-1.3-contributor")
    assert agent is not None
    assert record["client"] == {"base_url": "http://x:1/v1", "api_key": "sekret",
                                "headers": {"User-Agent": "dev-swarm/0.1"},
                                "timeout": 300.0, "max_retries": 1}
    assert record["model"]["name"] == "muse-spark-1.3-contributor"
    assert record["agent"]["system"] == "sys"


def test_build_agent_custom_empty_key_gets_placeholder(monkeypatch):
    record: dict = {}
    _install_fake_pydantic_ai(monkeypatch, record)
    _install_fake_openai(monkeypatch, record)
    monkeypatch.setenv("DEV_SWARM_API_BASE", "http://x:1/v1")
    monkeypatch.delenv("DEV_SWARM_API_KEY", raising=False)
    build_agent(dict, "sys", "custom:m")
    assert record["client"]["api_key"] == "not-needed"


def test_try_llm_reraises_config_errors(monkeypatch):
    from dev_swarm.agents.base import try_llm

    monkeypatch.delenv("DEV_SWARM_API_BASE", raising=False)
    with pytest.raises(ModelConfigError):
        try_llm(dict, "sys", "prompt", "custom:x")


def test_opencode_go_env_fallback(monkeypatch):
    from dev_swarm.llm import build_agent

    record: dict = {}
    _install_fake_pydantic_ai(monkeypatch, record)
    _install_fake_openai(monkeypatch, record)
    monkeypatch.delenv("DEV_SWARM_API_BASE", raising=False)
    monkeypatch.delenv("DEV_SWARM_API_KEY", raising=False)
    monkeypatch.setenv("OPENCODE_GO_API_BASE", "http://go:9/v1")
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "k123")
    build_agent(dict, "s", "custom:m")
    assert record["client"] == {"base_url": "http://go:9/v1", "api_key": "k123",
                                "headers": {"User-Agent": "dev-swarm/0.1"},
                                "timeout": 300.0, "max_retries": 1}


def test_run_custom_text_parses_json(monkeypatch):
    import dev_swarm.llm as llm_mod
    from pydantic import BaseModel

    class R(BaseModel):
        answer: str

    class FakeAgent:
        def __init__(self, *a, **k):
            pass

        def run_sync(self, prompt, **kwargs):
            return SimpleNamespace(output='Here you go:\n```json\n{"answer": "OK"}\n```')

    monkeypatch.setattr(llm_mod, "build_agent", lambda *a, **k: FakeAgent())
    out = llm_mod.run_custom_text(R, "sys", "hi", "custom:m", session_id="s1")
    assert out == R(answer="OK")


def test_run_custom_text_unparsable_returns_none(monkeypatch):
    import dev_swarm.llm as llm_mod
    from pydantic import BaseModel

    class R(BaseModel):
        answer: str

    class FakeAgent:
        def __init__(self, *a, **k):
            pass

        def run_sync(self, prompt, **kwargs):
            return SimpleNamespace(output="not json at all")

    monkeypatch.setattr(llm_mod, "build_agent", lambda *a, **k: FakeAgent())
    assert llm_mod.run_custom_text(R, "sys", "hi", "custom:m") is None


def test_mcp_plus_custom_warns_and_uses_text(monkeypatch):
    import dev_swarm.agents.base as base_mod
    from pydantic import BaseModel

    class R(BaseModel):
        answer: str

    received: dict = {}

    class FakeAgent:
        def __init__(self, *a, **k):
            received.update(k)

        def run_sync(self, prompt, **kwargs):
            assert received.get("toolsets", None) is None  # text path: no toolsets
            return SimpleNamespace(output='{"answer": "OK"}')

    monkeypatch.setattr(base_mod, "MCP_FACTORY", object())
    monkeypatch.setattr("dev_swarm.llm.build_agent", lambda *a, **k: FakeAgent())
    ctx = SimpleNamespace(
        step=SimpleNamespace(model="custom:m", mcp=None, system_prompt=""),
        agent_def=SimpleNamespace(mcp=["gh"], skill_docs={}, system_prompt="", model=None),
        config=SimpleNamespace(model=None), run_id="r1",
        runtime_warnings=[], mcp_servers={"gh": SimpleNamespace(url="http://x")}, ws=None,
    )
    out = base_mod.run_agent_llm(ctx, R, "hi", "sys")
    assert out == R(answer="OK")
    assert any("mcp" in w.lower() for w in ctx.runtime_warnings)


def test_run_agent_llm_planner_read_tools_no_unbound_cancel(tmp_path, monkeypatch):
    import threading

    import dev_swarm.agents.base as base_mod
    from pydantic import BaseModel

    from dev_swarm.workspace import Workspace

    class R(BaseModel):
        answer: str

    seen: dict = {}

    def fake_try_llm(output_type, system, prompt, model, **kwargs):
        seen.update(kwargs)
        return R(answer="OK")

    monkeypatch.setattr(base_mod, "try_llm", fake_try_llm)
    ws = Workspace(str(tmp_path))
    cancel = threading.Event()
    ctx = base_mod.AgentContext(
        ws=ws, config=base_mod.RunConfig(model="custom:muse-ember-9"),
        run_id="r1", task="t", cancel=cancel,
        agent_def=SimpleNamespace(role="planner", tools=["read"], mcp=[],
                                  skill_docs={}, system_prompt="", model=None,
                                  fallback_model=None, native_tools="auto"),  # type: ignore[arg-type]
    )
    out = base_mod.run_agent_llm(ctx, R, "hi", "sys")
    assert out == R(answer="OK")
    assert seen["capability"] is not None and seen["capability"].toolset is not None  # read toolset via capability
    assert seen["toolsets"] is None
    assert seen["cancel_event"] is cancel


def _capture_run(tmp_path, monkeypatch, agent_def):
    import dev_swarm.agents.base as base_mod
    from pydantic import BaseModel

    from dev_swarm.workspace import Workspace

    class R(BaseModel):
        answer: str

    seen: dict = {}

    def fake_try(output_type, system, prompt, model, **kwargs):
        seen.update(kwargs)
        return R(answer="OK")

    monkeypatch.setattr(base_mod, "try_llm", fake_try)
    ctx = base_mod.AgentContext(
        ws=Workspace(str(tmp_path)),
        config=base_mod.RunConfig(model="custom:muse-ember-9"),
        run_id="r1", task="t", coder_write_tools=True, coder_check=["true"],
        agent_def=agent_def,
    )
    assert base_mod.run_agent_llm(ctx, R, "hi", "sys") == R(answer="OK")
    return seen


def _coder_def(name: str, **extra):
    ns = dict(role="coder", tools=["read"], mcp=[], skill_docs={},
              system_prompt="", model=None, fallback_model=None, native_tools="auto", name=name)
    ns.update(extra)
    return SimpleNamespace(**ns)


def test_write_tools_default_only_builtin_coder(tmp_path, monkeypatch):
    # designer (coder role, other name): no write_file, no run_check by default
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("designer"))
    tools = seen["capability"].toolset.tools
    assert "write_file" not in tools and "run_check" not in tools
    # named coder: both tools present
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("coder"))
    tools = seen["capability"].toolset.tools
    assert "write_file" in tools and "run_check" in tools


def test_write_tools_per_agent_override(tmp_path, monkeypatch):
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("designer", write_tools=True))
    tools = seen["capability"].toolset.tools
    assert "write_file" in tools and "run_check" in tools
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("coder", write_tools=False))
    tools = seen["capability"].toolset.tools
    assert "write_file" not in tools and "run_check" in tools  # check stays (patch semantics)


def test_per_agent_tool_calls_limit_overrides_run_config(tmp_path, monkeypatch):
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("coder", tool_calls_limit=7))
    assert seen["usage_limits"].tool_calls_limit == 7
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("coder"))
    assert seen["usage_limits"].tool_calls_limit == 100  # run config default via RunConfig


def test_run_agent_llm_marks_fallback_when_model_degrades(tmp_path, monkeypatch):
    import dev_swarm.agents.base as base_mod

    from dev_swarm.workspace import Workspace

    monkeypatch.setattr(base_mod, "try_llm", lambda *a, **k: None)
    ctx = base_mod.AgentContext(
        ws=Workspace(str(tmp_path)),
        config=base_mod.RunConfig(model="custom:muse-ember-9"),
        run_id="r1", task="t", agent_def=_coder_def("coder"),  # type: ignore[arg-type]
    )
    assert base_mod.run_agent_llm(ctx, SimpleNamespace, "hi", "sys") is None
    assert ctx.fallback_used is True


def test_reasoning_effort_agent_overrides_project(tmp_path, monkeypatch):
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("coder", reasoning_effort="high"))
    assert seen["reasoning_effort"] == "high"
    seen = _capture_run(tmp_path, monkeypatch, _coder_def("coder"))
    assert seen["reasoning_effort"] is None  # unset everywhere: no setting sent


def test_summarize_model_and_keep_recent_resolve_per_agent(tmp_path, monkeypatch):
    import asyncio

    import dev_swarm.llm as llm_mod

    seen_model: dict = {}

    class _FakeAgent:
        def __init__(self, *a, **k):
            seen_model["model"] = a[2] if len(a) > 2 else k.get("model")

        async def run(self, text):
            return SimpleNamespace(output="S")

    monkeypatch.setattr(llm_mod, "build_agent", lambda *a, **k: _FakeAgent(*a, **k))
    seen_run = _capture_run(
        tmp_path, monkeypatch,
        _coder_def("coder", history_keep_recent=9, history_summary_model="custom:cheap",
                   history_compaction_strategy="summarize"))
    cap = seen_run["capability"]
    assert cap.keep_recent_turns == 9
    assert cap.summarizer is not None
    assert asyncio.run(cap.summarizer("hello")) == "S"
    assert seen_model["model"] == "custom:cheap"  # override wins over the run model
