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


class _TRP:
    pass


def _fake_history(turns: int, bulky_first: bool = True):
    from tests.test_coder_tolerant_patch import ModelResponse, ToolReturnPart, _Req

    hist: list = []
    for turn in range(turns):
        content = ToolReturnPart("x" * 5000) if (bulky_first and turn == 0) else ToolReturnPart("short")
        hist.append(_Req([content]))
        hist.append(ModelResponse())
    return hist


def test_compact_messages_windows_and_clears_old_tool_results():
    from dev_swarm.capability import compact_messages

    hist = _fake_history(30)
    original_first = hist[0].parts[0]
    out = compact_messages(hist, max_turns=20)
    # sliding window: first turn + most recent 19, request/response pairs intact
    assert len(out) == 40
    assert out[0].parts[0].content.startswith("[older tool result truncated:")
    assert len(original_first.content) == 5000  # non-destructive copy
    assert out[-2].parts[0].content == "short"  # recent turns intact
    # idempotent on already-compacted input
    again = compact_messages(out, max_turns=20)
    assert again[0].parts[0].content.startswith("[older tool result truncated:")


def test_process_history_runs_inside_tool_loop_and_caching_in_caps():
    from dataclasses import dataclass

    from pydantic_ai.capabilities import Caching

    @dataclass
    class CountingCap(DevSwarmCapability):
        calls: int = 0

        async def process_history(self, ctx, messages):
            self.calls += 1
            return await super().process_history(ctx, messages)

    def big() -> str:
        """Return bulky text."""
        return "y" * 5000

    cap = CountingCap(toolset=FunctionToolset([big]))
    agent = build_agent(str, "sys", "test", capabilities=cap.caps())
    result = agent.run_sync("hello")
    assert cap.calls >= 1  # invoked before model requests within the run
    assert result.output
    assert any(isinstance(c, Caching) for c in cap.caps())


def test_compact_messages_configurable_and_disableable():
    from dev_swarm.capability import compact_messages

    hist = _fake_history(6)
    hist[8].parts[0].content = "y" * 5000  # turn 5 (index 4): bulky recent result
    # disabled: unchanged content, fresh list
    out = compact_messages(hist, max_turns=0)
    assert len(out) == len(hist) and out[0].parts[0].content == "x" * 5000
    # keep_recent=2: turn 5 result intact, turn 1 result truncated to keep_chars
    out = compact_messages(hist, max_turns=20, keep_recent=2, tool_limit=100, keep_chars=3)
    assert out[0].parts[0].content.startswith("[older tool result truncated:")
    assert out[0].parts[0].content.endswith("xxx")
    assert out[8].parts[0].content == "y" * 5000
    # tool_limit=0 disables clearing but the window still applies
    out = compact_messages(hist, max_turns=3, tool_limit=0)
    assert len(out) == 6 and out[0].parts[0].content == "x" * 5000


def test_compact_preserves_read_file_results_and_off_by_default():
    from dev_swarm.capability import DevSwarmCapability, compact_messages
    from dev_swarm.config import ProjectConfig

    assert ProjectConfig().history_max_turns == 0
    assert DevSwarmCapability().max_history_turns == 0
    hist = _fake_history(6)
    hist[0].parts[0].tool_name = "read_file"
    out = compact_messages(hist, max_turns=20, keep_recent=2, tool_limit=100, keep_chars=3)
    assert out[0].parts[0].content == "x" * 5000  # read results never truncated


def test_tool_repeat_event_after_10_identical_calls():
    import asyncio

    from pydantic_ai.messages import FunctionToolCallEvent, ToolCallPart

    captured: list[tuple[str, dict]] = []
    observability.add_event_sink(lambda rid, kind, payload: captured.append((kind, payload)))
    cap = DevSwarmCapability(run_id="run-repeat-1", step_name="implement")
    handler = cap.event_handler()
    assert handler is not None

    async def stream():
        for i in range(12):
            yield FunctionToolCallEvent(
                part=ToolCallPart(tool_name="read_file", args={"path": "a.py"}, tool_call_id=str(i)),
                args_valid=True)

    asyncio.run(handler(None, stream()))
    reps = [p for k, p in captured if k == "tool_repeat"]
    assert reps and reps[0]["count"] == 10 and reps[0]["step"] == "implement"


def test_compact_strategies_window_clear_off():
    from dev_swarm.capability import compact_messages

    hist = _fake_history(10)  # turn 1 has a bulky result
    # window: turns dropped to first + recent, contents untouched
    out = compact_messages(hist, max_turns=4, keep_recent=2, tool_limit=100, keep_chars=3, strategy="window")
    assert len(out) == 8 and out[0].parts[0].content == "x" * 5000
    # clear: all turns kept, older result truncated
    out = compact_messages(hist, max_turns=20, keep_recent=2, tool_limit=100, keep_chars=3, strategy="clear")
    assert len(out) == 20 and out[0].parts[0].content.startswith("[older tool result truncated:")
    # off: unchanged even with a bound set
    out = compact_messages(hist, max_turns=4, strategy="off")
    assert len(out) == 20 and out[0].parts[0].content == "x" * 5000


def test_native_strategy_adds_provider_compaction_caps():
    from pydantic_ai.capabilities import CompactionThreshold, NativeCompaction

    cap = DevSwarmCapability(compaction_strategy="native")
    caps = cap.caps()
    assert any(isinstance(c, NativeCompaction) for c in caps)
    assert any(isinstance(c, CompactionThreshold) for c in caps)
    assert not any(isinstance(c, NativeCompaction) for c in DevSwarmCapability().caps())


def test_summarize_strategy_caches_and_refreshes_every_10_turns():
    import asyncio

    from dev_swarm.capability import DevSwarmCapability

    calls: list[str] = []

    async def fake_summarize(text: str) -> str:
        calls.append(text)
        return f"SUMMARY-{len(calls)}"

    cap = DevSwarmCapability(compaction_strategy="summarize", summarizer=fake_summarize,
                             keep_recent_turns=2)
    hist = _fake_history(12)
    out1 = asyncio.run(cap.process_history(None, hist))
    assert len(calls) == 1
    first = out1[0].parts[0].content
    assert "SUMMARY-1" in first
    # same history again: cached, no new summarizer call
    out2 = asyncio.run(cap.process_history(None, hist))
    assert len(calls) == 1 and out2[0].parts[0].content == first
    # 5 more turns aged in (<10): still cached, middle turns verbatim
    hist += _fake_history(5)
    out3 = asyncio.run(cap.process_history(None, hist))
    assert len(calls) == 1 and out3[0].parts[0].content == first
    # 6 more (11 total since summary): refresh
    hist += _fake_history(6)
    out4 = asyncio.run(cap.process_history(None, hist))
    assert len(calls) == 2 and "SUMMARY-2" in out4[0].parts[0].content


def test_summarize_survives_fed_back_processed_history():
    import asyncio

    from dev_swarm.capability import DevSwarmCapability

    calls: list[str] = []

    async def fake_summarize(text: str) -> str:
        calls.append(text)
        return f"SUMMARY-{len(calls)}"

    cap = DevSwarmCapability(compaction_strategy="summarize", summarizer=fake_summarize,
                             keep_recent_turns=2)
    hist = _fake_history(12)
    out1 = asyncio.run(cap.process_history(None, hist))
    assert len(calls) == 1
    # framework feeds the processed output back, plus one new turn
    hist2 = list(out1) + _fake_history(1)
    out2 = asyncio.run(cap.process_history(None, hist2))
    assert len(calls) == 1  # no re-summarize yet
    contents = [p.content for m in out2 for p in getattr(m, "parts", [])
                if isinstance(getattr(p, "content", None), str)]
    assert any("SUMMARY-1" in c for c in contents)
    assert len(out2) >= 5  # recent verbatim turns preserved (not dropped)
    # 11 more aged turns fed back: refresh happens, recent turns survive
    hist3 = list(out2) + _fake_history(11)
    out3 = asyncio.run(cap.process_history(None, hist3))
    assert len(calls) == 2
    contents3 = [p.content for m in out3 for p in getattr(m, "parts", [])
                 if isinstance(getattr(p, "content", None), str)]
    assert any("SUMMARY-2" in c for c in contents3)
    assert len(out3) >= 4


def test_summarize_refresh_threshold_and_input_cap_configurable():
    import asyncio

    from dev_swarm.capability import DevSwarmCapability

    calls: list[str] = []

    async def fake_summarize(text: str) -> str:
        calls.append(text)
        return f"SUMMARY-{len(calls)}"

    cap = DevSwarmCapability(compaction_strategy="summarize", summarizer=fake_summarize,
                             keep_recent_turns=2, summary_refresh_turns=3,
                             summary_max_chars=100)
    hist = _fake_history(12)
    out1 = asyncio.run(cap.process_history(None, hist))
    assert len(calls) == 1 and len(calls[0]) <= 100  # input cap respected
    # fed back + 3 aged turns: refresh threshold (3) reached -> rebuild
    hist2 = list(out1) + _fake_history(3)
    out2 = asyncio.run(cap.process_history(None, hist2))
    assert len(calls) == 2
    contents = [p.content for m in out2 for p in getattr(m, "parts", [])
                if isinstance(getattr(p, "content", None), str)]
    assert any("SUMMARY-2" in c for c in contents) and len(out2) >= 3
