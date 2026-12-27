"""Shared agent context + optional pydantic-ai LLM call with safe fallback."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypeVar

from .. import observability
from ..config import StepDef
from ..llm import ModelConfigError
from ..models import RunConfig
from ..workspace import Workspace

if TYPE_CHECKING:
    from ..config import AgentDef

T = TypeVar("T")

# Overridable in tests to avoid real MCP servers (run_with_mcp_servers(factory=...)).
MCP_FACTORY = None


@dataclass
class AgentContext:
    ws: Workspace
    config: RunConfig
    run_id: str
    task: str
    agent_def: AgentDef | None = None
    cancel: threading.Event | None = None
    step: StepDef | None = None
    mcp_servers: dict = field(default_factory=dict)
    runtime_warnings: list[str] = field(default_factory=list)
    extra_context: str = ""
    memory_digest: str = ""
    token_usage: list[tuple[int, int]] = field(default_factory=list)
    message_history: list = field(default_factory=list)  # per-agent conversation, harvested in place
    memory_store: object | None = None  # RunStore when a memory layer is bound to the run
    risk: str = "unknown"  # assessed risk from the most recent review in this run
    auto_merge_below: str = "off"  # project auto-merge threshold ("" = off)
    base_branch: str = ""  # effective base branch for auto-merge targeting
    commit_to_base: bool = False  # project policy: commit directly on current branch
    coder_check: list = field(default_factory=list)  # project check argv for the run_check tool (coder only)
    coder_write_tools: bool = False  # project opt-in: coder may write via native write_file tool
    context_pack: str = ""  # shared per-run repo context (tree + declared files), built after planning


def _warn(ctx: AgentContext, message: str) -> None:
    try:
        ctx.runtime_warnings.append(message)
    except Exception:
        pass


def resolve_model(ctx: AgentContext) -> str | None:
    """Effective model: step override wins over agent definition wins over run-level."""
    step = getattr(ctx, "step", None)
    if step is not None and getattr(step, "model", None):
        return step.model
    agent_def = getattr(ctx, "agent_def", None)
    if agent_def is not None and agent_def.model:
        return agent_def.model
    return ctx.config.model


def resolve_prompt(ctx: AgentContext, default: str) -> str:
    agent_def = getattr(ctx, "agent_def", None)
    if agent_def is not None and agent_def.system_prompt:
        return agent_def.system_prompt
    return default



def _make_tool_event_handler(run_id: str | None):
    """Async ProcessEventStream handler emitting redacted tool activity events."""
    if not run_id:
        return None
    from pydantic_ai.messages import FunctionToolCallEvent, FunctionToolResultEvent

    import time as _time

    _state = {"tools": 0, "t0": _time.monotonic()}

    async def _handler(ctx, stream) -> None:
        async for ev in stream:
            if isinstance(ev, FunctionToolCallEvent):
                part = ev.part
                observability.event(run_id, "tool_call", tool=part.tool_name,
                                    call_id=part.tool_call_id,
                                    args=str(getattr(part, "args", ""))[:300])
                _state["tools"] += 1
                if _state["tools"] % 10 == 0:
                    observability.event(
                        run_id, "progress", tool_calls=_state["tools"],
                        elapsed_ms=int((_time.monotonic() - _state["t0"]) * 1000))
            elif isinstance(ev, FunctionToolResultEvent):
                part = ev.part
                observability.event(run_id, "tool_result", tool=part.tool_name,
                                    call_id=part.tool_call_id,
                                    result=str(ev.content)[:300])

    return _handler


def try_llm(output_type: type[T], system: str, prompt: str, model: str | None,
            session_id: str | None = None, usage_sink: list | None = None,
            toolsets: list | None = None, deps=None,
            message_history: list | None = None, history_sink: list | None = None,
            cancel_event: threading.Event | None = None,
            native_tools: str = "auto", fallback_model: str | None = None,
            usage_limits=None, event_handler=None) -> T | None:
    """Try a real pydantic-ai call. Returns None when unavailable (no model/package/key).

    Explicit misconfiguration (ModelConfigError) and operator cancellation
    (RunCancelled) always propagate: a wrongly configured model must fail
    loudly, and a cancelled call must never silently fall back to heuristics.
    Custom endpoints use the text+parse path, except that with toolsets
    attached and native_tools="auto" they first probe the structured+tools
    path once per model (see llm.TOOLS_UNSUPPORTED): compatibility failures
    degrade to text within the same call and are remembered; transient
    failures degrade this call only. native_tools="on" never degrades.
    When usage_sink is given, reported (input, output) tokens are appended.
    When history_sink is given, it is replaced in place with the full
    conversation (all_messages()) after a successful call.
    """
    if not model:
        return None
    from pydantic_ai import RunCancelled, UsageLimitExceeded

    from ..llm import (STRUCTURED_UNSUPPORTED, TOOLS_UNSUPPORTED, ModelConfigError, _is_compat_failure,
                      profile_for_custom,
                      build_agent, cancellation_bridge, is_custom,
                      run_custom_text, usage_tuple)
    from ..observability import log

    try:
        with cancellation_bridge(cancel_event) as token:

            def _structured_call():
                agent = build_agent(output_type, system, model, session_id=session_id,
                                    toolsets=toolsets,
                                    deps_type=type(deps) if deps is not None else None,
                                    fallback_model=fallback_model, event_handler=event_handler)
                result = agent.run_sync(prompt, message_history=message_history or None,
                                        deps=deps, cancellation_token=token,
                                        usage_limits=usage_limits)
                if history_sink is not None and hasattr(result, "all_messages"):
                    history_sink[:] = result.all_messages()
                if usage_sink is not None:
                    u = usage_tuple(result)
                    if u is not None:
                        usage_sink.append(u)
                return result.output

            if is_custom(model):
                # Degradation ladder: structured+tools -> prompted+tools -> text.
                # Compat failures are remembered per stage (see llm sets);
                # transient failures degrade this call only.
                if bool(toolsets) and native_tools != "off" and model not in TOOLS_UNSUPPORTED:
                    if model not in STRUCTURED_UNSUPPORTED and profile_for_custom(model) is None:
                        try:
                            return _structured_call()
                        except (ModelConfigError, RunCancelled, UsageLimitExceeded):
                            raise
                        except Exception as exc:
                            if native_tools == "on":
                                raise
                            if _is_compat_failure(exc):
                                STRUCTURED_UNSUPPORTED.add(model)
                                log.warning(
                                    "custom model %s rejected structured tool output (%s); "
                                    "retrying with prompted output + tools", model, exc)
                    try:
                        from pydantic_ai import PromptedOutput

                        agent = build_agent(PromptedOutput(output_type), system, model,
                                            session_id=session_id, toolsets=toolsets,
                                            deps_type=type(deps) if deps is not None else None,
                                            fallback_model=fallback_model,
                                            event_handler=event_handler)
                        result = agent.run_sync(prompt, message_history=message_history or None,
                                                deps=deps, cancellation_token=token,
                                                usage_limits=usage_limits)
                        if history_sink is not None and hasattr(result, "all_messages"):
                            history_sink[:] = result.all_messages()
                        if usage_sink is not None:
                            u = usage_tuple(result)
                            if u is not None:
                                usage_sink.append(u)
                        return result.output
                    except (ModelConfigError, RunCancelled, UsageLimitExceeded):
                        raise
                    except Exception as exc:
                        if native_tools == "on":
                            raise
                        if _is_compat_failure(exc):
                            TOOLS_UNSUPPORTED.add(model)
                            log.warning(
                                "custom model %s rejected native tool calls (%s); "
                                "degrading to text path for this process", model, exc)
                        # auto: fall through to the text path for this call
                return run_custom_text(output_type, system, prompt, model, session_id,
                                       usage_sink=usage_sink,
                                       message_history=message_history,
                                       history_sink=history_sink,
                                       cancellation_token=token,
                                       usage_limits=usage_limits,
                                       fallback_model=fallback_model)
            return _structured_call()
    except (ModelConfigError, RunCancelled, UsageLimitExceeded):
        raise
    except Exception:
        if native_tools == "on" and is_custom(model):
            raise  # forced native tools: fail loudly instead of degrading
        return None


def run_agent_llm(ctx: AgentContext, output_type: type[T], prompt: str, default_system: str) -> T | None:
    """Model call honoring MCP attach: with servers + model, run via toolsets (async).

    Returns None when no model is configured (caller falls back to heuristics).
    MCP packages missing -> warn + plain call. Server failures raise (step fails).
    """
    from ..config import MCPServerDef

    model = resolve_model(ctx)
    agent_def = getattr(ctx, "agent_def", None)
    wanted: list[str] = list(getattr(agent_def, "mcp", None) or [])
    if not model:
        if wanted:
            _warn(ctx, "mcp servers requested but no model is configured; continuing without tools")
        return None
    system = resolve_prompt(ctx, default_system)
    skill_docs: dict = dict(getattr(agent_def, "skill_docs", None) or {})
    if skill_docs:
        skills_text = "\n\n".join(f"## Skill: {name}\n{doc}" for name, doc in skill_docs.items())
        system = f"{system}\n\n# Skills\n\n{skills_text}"
    # Native read tools (planner/coder with `read` granted): deps = workspace.
    read_toolsets: list = []
    deps = None
    role = getattr(agent_def, "role", None)
    _rt = getattr(agent_def, "resolved_tools", None)
    granted = _rt() if callable(_rt) else list(getattr(agent_def, "tools", None) or [])
    _store = getattr(ctx, "memory_store", None)
    _writer = None
    if _store is not None and getattr(ctx, "ws", None) is not None:
        _ws_root, _rid = str(ctx.ws.root), getattr(ctx, "run_id", "")
        _writer = lambda content, tags: _store.add_memory(_ws_root, content, tags, _rid)  # noqa: E731
    _write_tools = bool(role == "coder" and getattr(ctx, "coder_write_tools", False))
    cancel_event = getattr(ctx, "cancel", None)
    if role in ("planner", "coder") and getattr(ctx, "ws", None) is not None \
            and ("read" in granted or _writer is not None or _write_tools):
        from ..agent_tools import build_read_toolset

        _check_argv = list(getattr(ctx, "coder_check", None) or []) if role == "coder" else []
        read_toolsets = [build_read_toolset(
            writer=_writer, include_read="read" in granted,
            check_argv=_check_argv or None,
            check_timeout=float(getattr(ctx.config, "command_timeout", 120.0) or 120.0),
            cancel_event=cancel_event, write_tools=_write_tools)]
        deps = getattr(ctx, "ws", None)
        if _check_argv:
            system += ("\n\nYou have a `run_check` tool that runs the project check "
                       "command; use it to verify your work before finishing.")
        if _write_tools:
            system += ("\n\nYou have a `write_file` tool: write changes incrementally, "
                       "then verify with run_check if available and fix issues before finishing. "
                       "Your structured output then only needs a summary (edits/files may be empty).")
        if _writer is not None:
            system += ("\n\nYou have a `remember` tool: record durable repo facts "
                       "(conventions, gotchas, decisions) worth recalling in future runs. "
                       "Use it sparingly, one fact per call.")
    history = getattr(ctx, "message_history", None) or []
    event_handler = (_make_tool_event_handler(getattr(ctx, "run_id", None))
                     if observability.has_event_sinks() else None)
    fallback_model = getattr(agent_def, "fallback_model", None)
    try:
        from pydantic_ai import UsageLimits

        usage_limits = UsageLimits(
            request_limit=getattr(ctx.config, "request_limit", None),
            total_tokens_limit=getattr(ctx.config, "max_tokens", 0) or None,
            tool_calls_limit=getattr(ctx.config, "tool_calls_limit", 100) or None)
    except Exception:
        usage_limits = None
    native_mode = getattr(agent_def, "native_tools", "auto") or "auto"
    if not wanted:
        return try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None),
                          toolsets=read_toolsets or None, deps=deps,
                          message_history=history, history_sink=history,
                          cancel_event=cancel_event, native_tools=native_mode,
                          fallback_model=fallback_model, usage_limits=usage_limits,
                          event_handler=event_handler)
    from ..llm import is_custom

    if is_custom(model):
        _warn(ctx, "mcp tools need native tool calls, unsupported on custom endpoints; continuing without them")
        return try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None),
                          toolsets=read_toolsets or None, deps=deps,
                          message_history=history, history_sink=history,
                          cancel_event=cancel_event, native_tools=native_mode,
                          fallback_model=fallback_model, usage_limits=usage_limits,
                          event_handler=event_handler)
    available: dict[str, MCPServerDef] = getattr(ctx, "mcp_servers", None) or {}
    missing = [n for n in wanted if n not in available]
    if missing:
        raise RuntimeError(f"unknown MCP servers: {missing}")
    try:
        from ..mcp import MCPUnavailable, run_with_mcp_servers

        return run_with_mcp_servers(output_type, system, prompt, model,
                                    {n: available[n] for n in wanted}, factory=MCP_FACTORY,
                                    session_id=getattr(ctx, 'run_id', None),
                                    usage_sink=getattr(ctx, 'token_usage', None),
                                    extra_toolsets=read_toolsets,
                                    deps=deps,
                                    message_history=history, history_sink=history,
                                    cancel_event=cancel_event, fallback_model=fallback_model,
                                    usage_limits=usage_limits, event_handler=event_handler)
    except MCPUnavailable as exc:
        _warn(ctx, f"mcp unavailable, continuing without tools: {exc}")
        return try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None),
                          toolsets=read_toolsets or None, deps=deps,
                          message_history=history, history_sink=history,
                          cancel_event=cancel_event, native_tools=native_mode,
                          fallback_model=fallback_model, usage_limits=usage_limits,
                          event_handler=event_handler)
