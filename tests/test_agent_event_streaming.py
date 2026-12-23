"""Live tool-activity streaming via ProcessEventStream -> run events."""

from __future__ import annotations

from pathlib import Path

from dev_swarm import observability
from dev_swarm.agent_tools import build_read_toolset
from dev_swarm.agents.base import _make_tool_event_handler
from dev_swarm.llm import build_agent
from dev_swarm.workspace import Workspace


def _scripted_model():
    # TestModel supports streamed requests and calls every registered tool
    # once (tool errors from generated args are fine — we assert events).
    from pydantic_ai.models.test import TestModel

    return TestModel(custom_output_text="done")


def test_tool_events_stream_to_sink(tmp_path: Path):
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / "f.txt").write_text("hello-marker\n")
    (ws_dir / "a").write_text("hello-marker\n")  # TestModel generates path "a" for read_file
    captured: list[tuple[str, dict]] = []
    observability.add_event_sink(lambda rid, kind, payload: captured.append((kind, payload)))

    handler = _make_tool_event_handler("run-stream-1")
    agent = build_agent(str, "sys", _scripted_model(),  # type: ignore[arg-type]
                        toolsets=[build_read_toolset()], deps_type=Workspace,
                        event_handler=handler)
    result = agent.run_sync("read it", deps=Workspace(str(ws_dir)),
                            message_history=None)
    assert result.output == "done"
    kinds = [k for k, _ in captured]
    assert "tool_call" in kinds and "tool_result" in kinds
    call = next(p for k, p in captured if k == "tool_call")
    assert call.get("tool") == "read_file"


def test_no_handler_no_stream_capability():
    agent = build_agent(str, "sys", _scripted_model())  # type: ignore[arg-type]
    names = [type(c).__name__ for c in agent._root_capability.capabilities]  # noqa: SLF001
    assert "ProcessEventStream" not in names
    agent2 = build_agent(str, "sys", _scripted_model(),  # type: ignore[arg-type]
                         event_handler=_make_tool_event_handler("r2"))
    names2 = [type(c).__name__ for c in agent2._root_capability.capabilities]  # noqa: SLF001
    assert "ProcessEventStream" in names2
