"""DevSwarmCapability: one object carrying the per-call agent plumbing.

Replaces the plumbing that used to be assembled separately in
`agents/base.py` (read toolset), `llm.py` (resilience + event stream) and
`mcp.py` (async run): the native toolset, the tool/progress event handler,
and the resilience capabilities all travel together into `Agent(...)`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from pydantic_ai.capabilities import AbstractCapability

from . import observability
from .workspace import Workspace


# Tool names owned by dev-swarm's native toolset. The allowlist filter only
# ever removes these; foreign (MCP) tools keep their names untouched.
NATIVE_TOOL_NAMES = frozenset(
    {"read_file", "list_files", "grep", "remember", "run_check", "write_file"})


@dataclass
class DevSwarmCapability(AbstractCapability[Workspace]):
    """Per-call capability: native toolset + observability event stream."""

    toolset: object | None = None  # FunctionToolset[Workspace] (read/write/check/remember)
    run_id: str | None = None
    allowed_native_tools: frozenset | None = None  # None = no filtering

    def get_toolset(self):
        return self.toolset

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

        state = {"tools": 0, "t0": time.monotonic()}

        async def _handler(ctx, stream) -> None:
            async for ev in stream:
                if isinstance(ev, FunctionToolCallEvent):
                    part = ev.part
                    observability.event(run_id, "tool_call", tool=part.tool_name,
                                        call_id=part.tool_call_id,
                                        args=str(getattr(part, "args", ""))[:300])
                    state["tools"] += 1
                    if state["tools"] % 10 == 0:
                        observability.event(
                            run_id, "progress", tool_calls=state["tools"],
                            elapsed_ms=int((time.monotonic() - state["t0"]) * 1000))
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
