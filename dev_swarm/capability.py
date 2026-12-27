"""DevSwarmCapability: one object carrying the per-call agent plumbing.

Replaces the plumbing that used to be assembled separately in
`agents/base.py` (read toolset), `llm.py` (resilience + event stream) and
`mcp.py` (async run): the native toolset, the tool/progress event handler,
and the resilience capabilities all travel together into `Agent(...)`.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass

from pydantic_ai.capabilities import AbstractCapability

from . import observability
from .workspace import Workspace


# Tool names owned by dev-swarm's native toolset. The allowlist filter only
# ever removes these; foreign (MCP) tools keep their names untouched.
NATIVE_TOOL_NAMES = frozenset(
    {"read_file", "list_files", "grep", "remember", "run_check", "write_file"})


def compact_messages(messages: list, max_turns: int = 20, keep_recent: int = 5,
                     tool_limit: int = 1000, keep_chars: int = 500) -> list:
    """Bounded view of a conversation: sliding turn window + tool-result clearing.

    Turns are grouped request..response so a tool call is never split from
    its result. Bulky ToolReturnPart contents from older turns are replaced
    (on copies -- the input messages stay intact) by a truncated marker;
    the most recent *keep_recent* turns keep their full results. This is
    the compaction-lite strategy applied before every model request, so
    long tool loops stop resending megabytes of stale tool output.
    *max_turns* <= 0 disables compaction entirely; *tool_limit* <= 0
    disables tool-result clearing (the window still applies).
    """
    if max_turns <= 0 or len(messages) < 4:
        return list(messages)
    turns: list[list] = []
    current: list = []
    for msg in messages:
        current.append(msg)
        if type(msg).__name__ == "ModelResponse":
            turns.append(current)
            current = []
    if current:
        turns.append(current)
    if len(turns) > max_turns:
        turns = [turns[0]] if max_turns == 1 else [turns[0]] + turns[-(max_turns - 1):]
    split = max(0, len(turns) - max(0, keep_recent))
    out: list = []
    for turn in turns[:split]:
        for msg in turn:
            parts = getattr(msg, "parts", None) or []
            new_parts: list | None = None
            for i, part in enumerate(parts):
                content = getattr(part, "content", None)
                if tool_limit > 0 and type(part).__name__ == "ToolReturnPart" \
                        and isinstance(content, str) and len(content) > tool_limit and getattr(part, "tool_name", None) != "read_file":
                    if new_parts is None:
                        new_parts = list(parts)
                    try:
                        copied = copy.copy(part)
                        copied.content = (f"[older tool result truncated: {len(content)} chars]\n"
                                          + content[:keep_chars])
                        new_parts[i] = copied
                    except Exception:
                        pass
            if new_parts is None:
                out.append(msg)
            else:
                try:
                    msg_copy = copy.copy(msg)
                    msg_copy.parts = new_parts
                    out.append(msg_copy)
                except Exception:
                    out.append(msg)
    for turn in turns[split:]:
        out.extend(turn)
    return out


@dataclass
class DevSwarmCapability(AbstractCapability[Workspace]):
    """Per-call capability: native toolset + observability event stream."""

    toolset: object | None = None  # FunctionToolset[Workspace] (read/write/check/remember)
    run_id: str | None = None
    allowed_native_tools: frozenset | None = None  # None = no filtering
    max_history_turns: int = 0  # within-call compaction bound applied by process_history; 0 = off
    step_name: str = ""  # current pipeline step, stamped on progress/repeat events
    keep_recent_turns: int = 5
    tool_result_limit: int = 1000
    tool_result_keep: int = 500

    def get_toolset(self):
        return self.toolset

    async def process_history(self, ctx, messages):
        """Compact the conversation before each model request (fail-open)."""
        try:
            return compact_messages(messages, self.max_history_turns,
                                    self.keep_recent_turns, self.tool_result_limit,
                                    self.tool_result_keep)
        except Exception:
            return messages

    async def _prepare_tools_filter(self, ctx, tool_defs):
        """PrepareTools hook: drop native tools outside this role's allowlist."""
        allowed = self.allowed_native_tools
        if allowed is None:
            return tool_defs
        return [td for td in tool_defs
                if td.name not in NATIVE_TOOL_NAMES or td.name in allowed]

    def event_handler(self):
        """ProcessEventStream handler emitting tool_call/tool_result/progress
        events (progress throttled to every 10 tool calls). None when no run
        id is set or no event sink is bound."""
        run_id = self.run_id
        if not run_id or not observability.has_event_sinks():
            return None
        from pydantic_ai.messages import FunctionToolCallEvent, FunctionToolResultEvent

        state = {"tools": 0, "t0": time.monotonic(), "seen": {}}

        async def _handler(ctx, stream) -> None:
            async for ev in stream:
                if isinstance(ev, FunctionToolCallEvent):
                    part = ev.part
                    observability.event(run_id, "tool_call", tool=part.tool_name,
                                        call_id=part.tool_call_id,
                                        args=str(getattr(part, "args", ""))[:300])
                    state["tools"] += 1
                    if state["tools"] % 10 == 0:
                        payload: dict = {"tool_calls": state["tools"],
                                         "elapsed_ms": int((time.monotonic() - state["t0"]) * 1000)}
                        if self.step_name:
                            payload["step"] = self.step_name
                        observability.event(run_id, "progress", **payload)
                    key = (part.tool_name, str(getattr(part, "args", ""))[:200])
                    state["seen"][key] = state["seen"].get(key, 0) + 1
                    if state["seen"][key] >= 10 and state["seen"][key] % 10 == 0:
                        rep: dict = {"tool": part.tool_name, "count": state["seen"][key]}
                        if self.step_name:
                            rep["step"] = self.step_name
                        observability.event(run_id, "tool_repeat", **rep)
                elif isinstance(ev, FunctionToolResultEvent):
                    part = ev.part
                    observability.event(run_id, "tool_result", tool=part.tool_name,
                                        call_id=part.tool_call_id,
                                        result=str(ev.content)[:300])

        return _handler

    def caps(self, fallback_model: str | None = None) -> list:
        """Full capability list for `Agent(capabilities=...)`: self, then
        resilience (retry/fallback), then the event stream when active."""
        from .llm import _resilience_capabilities

        out: list = [self, *_resilience_capabilities(fallback_model)]
        try:
            from pydantic_ai.capabilities import Caching

            out.append(Caching())
        except Exception:
            pass
        if self.allowed_native_tools is not None:
            try:
                from pydantic_ai.capabilities import PrepareTools

                out.append(PrepareTools(self._prepare_tools_filter))
            except Exception:
                pass
        handler = self.event_handler()
        if handler is not None:
            try:
                from pydantic_ai.capabilities import ProcessEventStream

                out.append(ProcessEventStream(handler))
            except Exception:
                pass
        return out
