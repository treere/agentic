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


def _turns(messages: list) -> list[list]:
    """Group messages into request..response turns (never split a tool pair)."""
    turns: list[list] = []
    current: list = []
    for msg in messages:
        current.append(msg)
        if type(msg).__name__ == "ModelResponse":
            turns.append(current)
            current = []
    if current:
        turns.append(current)
    return turns


def _turn_text(turns: list[list], max_chars: int = 30000) -> str:
    """Serialize turns to plain text for the summarizer (bounded)."""
    parts: list[str] = []
    total = 0
    for turn in turns:
        for msg in turn:
            for part in getattr(msg, "parts", None) or []:
                content = getattr(part, "content", None)
                if not isinstance(content, str):
                    content = str(getattr(part, "args", "") or type(part).__name__)
                piece = content[:1500]
                parts.append(piece)
                total += len(piece)
                if max_chars > 0 and total >= max_chars:
                    return "\n".join(parts)[:max_chars]
    text = "\n".join(parts)
    return text[:max_chars] if max_chars > 0 else text


def compact_messages(messages: list, max_turns: int = 20, keep_recent: int = 5,
                     tool_limit: int = 1000, keep_chars: int = 500,
                     strategy: str = "lite") -> list:
    """Bounded view of a conversation under a compaction strategy.

    Strategies: "lite" = sliding window + tool-result clearing (default),
    "window" = sliding window only, "clear" = tool-result clearing only,
    "off" (or max_turns <= 0) = unchanged. "summarize"/"native" are handled
    by DevSwarmCapability (model call / provider), not here. Older tool
    results are replaced on copies; read_file results are never truncated.
    """
    if strategy == "off" or max_turns <= 0 or len(messages) < 4:
        return list(messages)
    turns = _turns(messages)
    if strategy in ("lite", "window") and len(turns) > max_turns:
        turns = [turns[0]] if max_turns == 1 else [turns[0]] + turns[-(max_turns - 1):]
    if strategy == "window":
        return [msg for turn in turns for msg in turn]
    split = max(0, len(turns) - max(0, keep_recent))
    out: list = []
    for turn in turns[:split]:
        for msg in turn:
            parts = getattr(msg, "parts", None) or []
            new_parts: list | None = None
            for i, part in enumerate(parts):
                content = getattr(part, "content", None)
                if tool_limit > 0 and type(part).__name__ == "ToolReturnPart" \
                        and isinstance(content, str) and len(content) > tool_limit \
                        and getattr(part, "tool_name", None) != "read_file":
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
    summary_refresh_turns: int = 10  # aged turns before rebuilding the summary
    summary_max_chars: int = 30000  # summarizer input cap (0 = no total cap)
    compaction_strategy: str = "lite"  # lite|window|clear|summarize|native|off
    summarizer: object | None = None  # async callable(text)->str for "summarize"
    _summarized_turns: int = 0  # summarize cache: turns already folded into _summary_text
    _summary_text: str = ""

    def get_toolset(self):
        return self.toolset

    async def process_history(self, ctx, messages):
        """Compact the conversation before each model request (fail-open)."""
        try:
            if self.compaction_strategy == "native":
                return messages  # provider compacts via NativeCompaction+threshold
            if self.compaction_strategy == "summarize" and self.summarizer is not None:
                return await self._summarize_history(messages)
            return compact_messages(messages, self.max_history_turns,
                                    self.keep_recent_turns, self.tool_result_limit,
                                    self.tool_result_keep, self.compaction_strategy)
        except Exception:
            try:
                return compact_messages(messages, self.max_history_turns,
                                        self.keep_recent_turns, self.tool_result_limit,
                                        self.tool_result_keep, "lite")
            except Exception:
                return messages

    async def _summarize_history(self, messages):
        """Replace older turns with a cached LLM summary + verbatim middle turns.

        The summary is rebuilt only once at least 10 more turns have aged
        past the recent window; in between, previously summarized turns
        stay folded and newer middle turns pass through verbatim. The
        hook is idempotent when the framework feeds processed messages
        back in: an existing summary marker at the head is detected,
        adopted as the cached summary, and stripped before re-grouping,
        so verbatim turns are never dropped by index arithmetic.
        """
        prefix = "[summary of earlier conversation]\n"
        msgs = list(messages)
        existing = None
        if msgs:
            first_parts = list(getattr(msgs[0], "parts", None) or [])
            for i, part in enumerate(first_parts):
                content = getattr(part, "content", None)
                if isinstance(content, str) and content.startswith(prefix):
                    existing = content[len(prefix):]
                    rest = first_parts[:i] + first_parts[i + 1:]
                    if rest:
                        try:
                            head = copy.copy(msgs[0])
                            head.parts = rest
                            msgs[0] = head
                        except Exception:
                            msgs = msgs[1:]
                    else:
                        msgs = msgs[1:]
                    break
        if existing:
            self._summary_text = existing
        covered_before = self._summarized_turns if existing else 0
        turns = _turns(msgs)
        split_rel = max(0, len(turns) - max(0, self.keep_recent_turns))
        if split_rel <= 0 and not existing:
            return list(messages)
        aged_total = covered_before + split_rel
        refreshed = False
        if not self._summary_text or aged_total - self._summarized_turns >= self.summary_refresh_turns:
            text = ((self._summary_text + "\n") if existing and self._summary_text else "") \
                + _turn_text(turns[:split_rel], self.summary_max_chars)
            summary = await self.summarizer(text)  # type: ignore[operator]
            if summary:
                self._summary_text = str(summary)
                self._summarized_turns = aged_total
                refreshed = True
        if not self._summary_text:
            return compact_messages(messages, self.max_history_turns,
                                    self.keep_recent_turns, self.tool_result_limit,
                                    self.keep_chars, "lite")
        from pydantic_ai.messages import ModelRequest, UserPromptPart

        out: list = [ModelRequest(parts=[UserPromptPart(
            content=f"[summary of earlier conversation]\n{self._summary_text}")])]
        if refreshed:
            start_at = split_rel
        elif existing:
            start_at = 0  # current verbatim turns are all not-yet-folded
        else:
            start_at = self._summarized_turns  # same uncompacted list re-presented
        for turn in turns[start_at:]:
            out.extend(turn)
        return out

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
        if self.compaction_strategy == "native":
            try:
                from pydantic_ai.capabilities import CompactionThreshold, NativeCompaction

                out.append(NativeCompaction())
                out.append(CompactionThreshold())
            except Exception:
                pass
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
