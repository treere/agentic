"""Custom-endpoint native-tool probe: degrade, remember, never degrade on cancel."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from pydantic_ai import ModelHTTPError, RunCancelled

import dev_swarm.llm as llm_mod
from dev_swarm.agents.base import try_llm


class _R(BaseModel):
    answer: str


class _FakeTextAgent:
    """Text path agent: build_agent(str, ...) returns JSON text output."""

    def __init__(self, record: dict):
        self.record = record

    def run_sync(self, prompt, **kwargs):
        self.record["text_calls"] = self.record.get("text_calls", 0) + 1
        return SimpleNamespace(output='{"answer": "OK"}',
                               all_messages=lambda: ["hist-msg"])


class _FakeStructuredAgent:
    def __init__(self, record: dict, exc: BaseException | None):
        self.record = record
        self.exc = exc

    def run_sync(self, prompt, **kwargs):
        self.record["structured_calls"] = self.record.get("structured_calls", 0) + 1
        if self.exc is not None:
            raise self.exc
        return SimpleNamespace(output=_R(answer="OK"), all_messages=lambda: ["hist-msg"])


def _install(monkeypatch: pytest.MonkeyPatch, record: dict, exc: BaseException | None,
             prompted_exc: BaseException | None = None):
    from pydantic_ai import PromptedOutput

    class _FakePromptedAgent(_FakeStructuredAgent):
        def run_sync(self, prompt, **kwargs):
            self.record["prompted_calls"] = self.record.get("prompted_calls", 0) + 1
            if self.exc is not None:
                raise self.exc
            return SimpleNamespace(output=_R(answer="OK"), all_messages=lambda: ["hist-msg"])

    def fake_build_agent(output_type, system, model, **kwargs):
        if output_type is str:
            return _FakeTextAgent(record)
        if isinstance(output_type, PromptedOutput):
            # stage-2 prompted attempt carries tools (legacy toolsets, or a
            # DevSwarmCapability with a toolset); the run_custom_text fallback
            # builds the same output_type with a toolset-less capability
            caps = kwargs.get("capabilities") or []
            has_cap_tools = bool(caps) and getattr(caps[0], "toolset", None) is not None
            return _FakePromptedAgent(record, prompted_exc if (kwargs.get("toolsets") or has_cap_tools) else None)
        return _FakeStructuredAgent(record, exc)

    monkeypatch.setattr(llm_mod, "build_agent", fake_build_agent)
    return record


@pytest.fixture(autouse=True)
def _clean_unsupported():
    llm_mod.TOOLS_UNSUPPORTED.clear()
    llm_mod.STRUCTURED_UNSUPPORTED.clear()
    yield
    llm_mod.TOOLS_UNSUPPORTED.clear()
    llm_mod.STRUCTURED_UNSUPPORTED.clear()


def test_compat_failure_degrades_through_stages_and_is_remembered(monkeypatch: pytest.MonkeyPatch):
    exc = ModelHTTPError(400, "custom:probe-a", "bad tool def")
    record = _install(monkeypatch, {}, exc, prompted_exc=exc)
    out = try_llm(_R, "sys", "hi", "custom:probe-a", toolsets=[object()])
    assert out == _R(answer="OK")  # completed via text path after both stages
    # prompted_calls: stage-2 attempt + the text-fallback build (also prompted, no toolsets)
    assert record["structured_calls"] == 1 and record["prompted_calls"] == 2
    assert "custom:probe-a" in llm_mod.STRUCTURED_UNSUPPORTED
    assert "custom:probe-a" in llm_mod.TOOLS_UNSUPPORTED
    # second call: no re-probe at either stage, straight to text
    out2 = try_llm(_R, "sys", "hi", "custom:probe-a", toolsets=[object()])
    assert out2 == _R(answer="OK")
    assert record["structured_calls"] == 1 and record["prompted_calls"] == 3
    assert record.get("text_calls", 0) == 0  # fallback builds are prompted agents now


def test_prompted_stage_succeeds_after_structured_rejection(monkeypatch: pytest.MonkeyPatch):
    record = _install(monkeypatch, {},
                      ModelHTTPError(400, "custom:probe-p", "named tool_choice unsupported"),
                      prompted_exc=None)
    out = try_llm(_R, "sys", "hi", "custom:probe-p", toolsets=[object()])
    assert out == _R(answer="OK")
    assert record["structured_calls"] == 1 and record["prompted_calls"] == 1
    assert record.get("text_calls", 0) == 0
    assert "custom:probe-p" in llm_mod.STRUCTURED_UNSUPPORTED
    assert "custom:probe-p" not in llm_mod.TOOLS_UNSUPPORTED
    # second call starts at the prompted stage
    try_llm(_R, "sys", "hi", "custom:probe-p", toolsets=[object()])
    assert record["structured_calls"] == 1 and record["prompted_calls"] == 2


def test_transient_failure_degrades_but_not_remembered(monkeypatch: pytest.MonkeyPatch):
    record = _install(monkeypatch, {}, ConnectionError("gateway blip"))
    out = try_llm(_R, "sys", "hi", "custom:probe-b", toolsets=[object()])
    assert out == _R(answer="OK")
    assert "custom:probe-b" not in llm_mod.TOOLS_UNSUPPORTED
    assert "custom:probe-b" not in llm_mod.STRUCTURED_UNSUPPORTED
    try_llm(_R, "sys", "hi", "custom:probe-b", toolsets=[object()])
    assert record["structured_calls"] == 2  # probes again next call (stage 1 per call)


def test_cancel_never_degrades(monkeypatch: pytest.MonkeyPatch):
    record = _install(monkeypatch, {}, RunCancelled("cancelled"))
    with pytest.raises(RunCancelled):
        try_llm(_R, "sys", "hi", "custom:probe-c", toolsets=[object()])
    assert record.get("text_calls", 0) == 0
    assert "custom:probe-c" not in llm_mod.TOOLS_UNSUPPORTED


def test_off_never_probes(monkeypatch: pytest.MonkeyPatch):
    record = _install(monkeypatch, {}, ModelHTTPError(400, "custom:probe-d", "bad"))
    out = try_llm(_R, "sys", "hi", "custom:probe-d", toolsets=[object()], native_tools="off")
    assert out == _R(answer="OK")
    assert record.get("structured_calls", 0) == 0


def test_on_propagates_failure(monkeypatch: pytest.MonkeyPatch):
    record = _install(monkeypatch, {}, ModelHTTPError(400, "custom:probe-e", "bad"))
    with pytest.raises(ModelHTTPError):
        try_llm(_R, "sys", "hi", "custom:probe-e", toolsets=[object()], native_tools="on")
    assert record.get("text_calls", 0) == 0


def test_probe_success_uses_tools_path(monkeypatch: pytest.MonkeyPatch):
    record = _install(monkeypatch, {}, None)
    out = try_llm(_R, "sys", "hi", "custom:probe-f", toolsets=[object()])
    assert out == _R(answer="OK")
    assert record["structured_calls"] == 1
    assert record.get("text_calls", 0) == 0
    assert "custom:probe-f" not in llm_mod.TOOLS_UNSUPPORTED


def test_profile_registry_matches_known_gateway():
    assert llm_mod.profile_for_custom("custom:muse-ember-1.1")["supports_forced_tool_choice"] is False
    assert llm_mod.profile_for_custom("custom:muse-ember-1.1")["default_structured_output_mode"] == "prompted"
    assert llm_mod.profile_for_custom("custom:other-model") is None
    assert llm_mod.profile_for_custom("openai:gpt-4o") is None


def test_profiled_model_skips_structured_stage(monkeypatch):
    record = _install(monkeypatch, {}, None, prompted_exc=None)
    out = try_llm(_R, "sys", "hi", "custom:muse-ember-9", toolsets=[object()])
    assert out == _R(answer="OK")
    assert record.get("structured_calls", 0) == 0  # profiled: straight to prompted
    assert record["prompted_calls"] == 1
    assert record.get("text_calls", 0) == 0


def test_run_custom_text_uses_prompted_output(monkeypatch):
    from types import SimpleNamespace as _NS

    from pydantic_ai import PromptedOutput

    seen: dict = {}

    def fake_build(output_type, system, model, **kwargs):
        seen["output_type"] = output_type

        class _A:
            def run_sync(self, prompt, **kw):
                return _NS(output=_R(answer="OK"), all_messages=lambda: [])

        return _A()

    monkeypatch.setattr(llm_mod, "build_agent", fake_build)
    out = llm_mod.run_custom_text(_R, "sys", "hi", "custom:muse-ember-9")
    assert isinstance(seen["output_type"], PromptedOutput)
    assert out == _R(answer="OK")


def test_transient_provider_error_propagates(monkeypatch):
    from pydantic_ai import ModelHTTPError

    def boom(*a, **k):
        raise ModelHTTPError(429, "openai:gpt-4o", "quota exceeded")

    monkeypatch.setattr(llm_mod, "build_agent", boom)
    with pytest.raises(ModelHTTPError):
        try_llm(_R, "sys", "hi", "openai:gpt-4o")


def test_compat_error_degrades_to_none(monkeypatch):
    from pydantic_ai import ModelHTTPError

    def boom(*a, **k):
        raise ModelHTTPError(400, "openai:gpt-4o", "bad tool def")

    monkeypatch.setattr(llm_mod, "build_agent", boom)
    assert try_llm(_R, "sys", "hi", "openai:gpt-4o") is None
