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
    history_max_turns: int = 0  # within-call compaction bound (0 = off); agent may override
    history_keep_recent: int = 5
    history_tool_result_limit: int = 1000
    history_tool_result_keep: int = 500
    history_compaction_strategy: str = "lite"  # project within-call strategy
    reasoning_effort: str = ""  # project reasoning effort ("" = unset)
    history_summary_refresh_turns: int = 10
    history_summary_max_chars: int = 30000
    history_summary_model: str = ""
    fallback_used: bool = False  # set when a configured model degraded to None (heuristic path)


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
    """Async ProcessEventStream handler (see DevSwarmCapability.event_handler)."""
    if not run_id:
        return None
    from ..capability import DevSwarmCapability

    return DevSwarmCapability(run_id=run_id).event_handler()


def try_llm(output_type: type[T], system: str, prompt: str, model: str | None,
            session_id: str | None = None, usage_sink: list | None = None,
            toolsets: list | None = None, deps=None,
            message_history: list | None = None, history_sink: list | None = None,
            cancel_event: threading.Event | None = None,
            native_tools: str = "auto", fallback_model: str | None = None,
            usage_limits=None, event_handler=None, capability=None,
            reasoning_effort: str | None = None) -> T | None:
    """Try a real pydantic-ai call. Returns None when unavailable (no model/package/key).

    Explicit misconfiguration (ModelConfigError) and operator cancellation
    (RunCancelled) always propagate: a wrongly configured model must fail
    loudly, and a cancelled call must never silently fall back to heuristics.
    Custom endpoints use the text+parse path, except that with toolsets
    attached and native_tools="auto" they first probe the structured+tools
    path once per model (see llm.TOOLS_UNSUPPORTED): compatibility failures
    degrade to text within the same call and are remembered; transient
    failures degrade this call only. native_tools="on" never degrades.
    Non-compat failures (429/5xx/timeouts/auth/unknown model) propagate
    after the built-in retries instead of returning None: with a model
    configured, a provider error must fail the step, not silently fall
    back to heuristics. Compat failures at every stage still degrade
    to None (the caller marks the heuristic fallback on the step).
    When usage_sink is given, reported (input, output) tokens are appended.
    When history_sink is given, it is replaced in place with the full
    conversation (all_messages()) after a successful call.
    """
    if not model:
        return None
    from pydantic_ai import RunCancelled, UsageLimitExceeded

    from ..llm import (STRUCTURED_UNSUPPORTED, TOOLS_UNSUPPORTED, ModelConfigError, _is_compat_failure,
                      profile_for_custom,
                      build_agent, cancellation_bridge, harvest, is_custom,
                      run_custom_text)
    from ..observability import log

    try:
        with cancellation_bridge(cancel_event) as token:

            caps = capability.caps(fallback_model) if capability is not None else None

            def _sync_call(out_type):
                agent = build_agent(out_type, system, model, session_id=session_id,
                                    toolsets=toolsets, capabilities=caps,
                                    deps_type=type(deps) if deps is not None else None,
                                    fallback_model=fallback_model, event_handler=event_handler,
                                    reasoning_effort=reasoning_effort)
                result = agent.run_sync(prompt, message_history=message_history or None,
                                        deps=deps, cancellation_token=token,
                                        usage_limits=usage_limits)
                harvest(result, history_sink, usage_sink)
                return result.output

            def _structured_call():
                return _sync_call(output_type)

            if is_custom(model):
                # Degradation ladder: structured+tools -> prompted+tools -> text.
                # Compat failures are remembered per stage (see llm sets);
                # transient failures degrade this call only.
                has_tools = bool(toolsets) or (capability is not None and capability.toolset is not None)
                if has_tools and native_tools != "off" and model not in TOOLS_UNSUPPORTED:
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

                        return _sync_call(PromptedOutput(output_type))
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
                                       fallback_model=fallback_model,
                                        reasoning_effort=reasoning_effort)
            return _structured_call()
    except (ModelConfigError, RunCancelled, UsageLimitExceeded):
        raise
    except Exception as exc:
        if native_tools == "on" and is_custom(model):
            raise  # forced native tools: fail loudly instead of degrading
        status = getattr(exc, "status_code", None)
        from pydantic_ai import ModelFeatureUnsupportedError

        compat = isinstance(exc, ModelFeatureUnsupportedError) or status in (400, 422)
        if compat:
            log.warning("model %s rejected call as incompatible (%s); degrading to fallback",
                        model, exc)
            return None
        log.warning("model call failed (%s): %s", type(exc).__name__, str(exc)[:300])
        raise


def run_agent_llm(ctx: AgentContext, output_type: type[T], prompt: str, default_system: str) -> T | None:
    """Model call honoring MCP attach: with servers + model, run via toolsets (async).

    Returns None when no model is configured (caller falls back to heuristics).
    MCP packages missing -> warn + plain call. Server failures raise (step fails).
    """
    from ..config import MCPServerDef

    model = resolve_model(ctx)

    def _finish(result):
        # A configured model that degraded to None means the caller is
        # about to use heuristics: mark it so the step event/routing can
        # tell a real model result from a silent fallback.
        if result is None and model:
            try:
                ctx.fallback_used = True
            except Exception:
                pass
        return result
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
    # Write/check tools default to the built-in agent named "coder" only:
    # other coder-role agents (e.g. a designer authoring specs) must opt in
    # per agent (write_tools = true), and the project flag still gates both.
    _agent_name = getattr(agent_def, "name", "") or ""
    _wt_override = getattr(agent_def, "write_tools", None)
    _write_eligible = bool(role == "coder" and (_wt_override is True
                         or (_wt_override is None and _agent_name == "coder")))
    _write_tools = bool(_write_eligible and getattr(ctx, "coder_write_tools", False))
    _project_write = _write_tools
    _check_eligible = bool(role == "coder" and (_agent_name == "coder" or _wt_override is True))
    cancel_event = getattr(ctx, "cancel", None)
    if role in ("planner", "coder", "reviewer") and getattr(ctx, "ws", None) is not None \
            and ("read" in granted or _writer is not None or _write_tools):
        from ..agent_tools import build_read_toolset

        # Toolsets are built with every configured native tool; the
        # capability's PrepareTools allowlist (per role, below) decides what
        # the model actually sees -- reviewer gets read-only tools only.
        _check_argv = list(getattr(ctx, "coder_check", None) or []) if _check_eligible else []
        read_toolsets = [build_read_toolset(
            writer=_writer, include_read="read" in granted,
            check_argv=_check_argv or None,
            check_timeout=float(getattr(ctx.config, "command_timeout", 120.0) or 120.0),
            cancel_event=cancel_event, write_tools=_project_write)]
        deps = getattr(ctx, "ws", None)
        if _check_argv and role == "coder":
            system += ("\n\nYou have a `run_check` tool that runs the project check "
                       "command; use it to verify your work before finishing.")
        if role == "reviewer":
            system += ("\n\nYou have read-only tools (read_file, list_files, grep) "
                       "to inspect the workspace while reviewing.")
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
    # One capability carries the native toolset + event stream into every
    # path below (sync/custom/MCP); falls back to legacy args if unavailable.
    try:
        from ..capability import DevSwarmCapability

        _READ_ONLY = frozenset({"read_file", "list_files", "grep"})
        _allowed = {
            "planner": _READ_ONLY | {"remember"},
            "coder": _READ_ONLY | {"remember", "run_check", "write_file"},
            "reviewer": _READ_ONLY,
        }.get(role)
        _hist_turns = getattr(agent_def, "history_max_turns", None)
        _strategy = (getattr(agent_def, "history_compaction_strategy", None)
                     or getattr(ctx, "history_compaction_strategy", "lite") or "lite")
        _summarizer = None
        _summ_model = (getattr(agent_def, "history_summary_model", None)
                       or getattr(ctx, "history_summary_model", "") or model)
        if _strategy == "summarize" and model:
            async def _summarize(text: str) -> str:
                from ..llm import build_agent as _build_agent

                _agent = _build_agent(
                    str,
                    "You summarize earlier conversation turns for an agent. Preserve "
                    "file paths, decisions, names and error messages verbatim; be concise.",
                    _summ_model, session_id=getattr(ctx, "run_id", None),
                    fallback_model=getattr(agent_def, "fallback_model", None))
                _res = await _agent.run(text)
                return str(_res.output)

            _summarizer = _summarize
        capability = DevSwarmCapability(
            toolset=read_toolsets[0] if read_toolsets else None,
            run_id=getattr(ctx, "run_id", None),
            allowed_native_tools=_allowed,
            max_history_turns=int(_hist_turns) if _hist_turns is not None
            else int(getattr(ctx, "history_max_turns", 20)),
            keep_recent_turns=int(
                getattr(agent_def, "history_keep_recent", None)
                if getattr(agent_def, "history_keep_recent", None) is not None
                else getattr(ctx, "history_keep_recent", 5)),
            summary_refresh_turns=int(
                getattr(agent_def, "history_summary_refresh_turns", None)
                if getattr(agent_def, "history_summary_refresh_turns", None) is not None
                else getattr(ctx, "history_summary_refresh_turns", 10)),
            summary_max_chars=int(getattr(ctx, "history_summary_max_chars", 30000)),
            tool_result_limit=int(getattr(ctx, "history_tool_result_limit", 1000)),
            tool_result_keep=int(getattr(ctx, "history_tool_result_keep", 500)),
            compaction_strategy=_strategy, summarizer=_summarizer,
            step_name=(getattr(getattr(ctx, "step", None), "name", "") or ""))
    except Exception:
        capability = None
    fallback_model = getattr(agent_def, "fallback_model", None)
    _tool_calls = getattr(agent_def, "tool_calls_limit", None)
    _effort = (getattr(agent_def, "reasoning_effort", None)
               or getattr(ctx, "reasoning_effort", "") or None)
    try:
        from pydantic_ai import UsageLimits

        usage_limits = UsageLimits(
            request_limit=getattr(ctx.config, "request_limit", None),
            total_tokens_limit=getattr(ctx.config, "max_tokens", 0) or None,
            tool_calls_limit=(_tool_calls if _tool_calls is not None
                              else getattr(ctx.config, "tool_calls_limit", 100)) or None)
    except Exception:
        usage_limits = None
    native_mode = getattr(agent_def, "native_tools", "auto") or "auto"
    if not wanted:
        return _finish(try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None),
                          toolsets=None if capability else read_toolsets or None, deps=deps,
                          message_history=history, history_sink=history,
                          cancel_event=cancel_event, native_tools=native_mode,
                          fallback_model=fallback_model, usage_limits=usage_limits,
                          event_handler=None if capability else event_handler,
                          capability=capability, reasoning_effort=_effort))
    from ..llm import is_custom

    if is_custom(model):
        _warn(ctx, "mcp tools need native tool calls, unsupported on custom endpoints; continuing without them")
        return _finish(try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None),
                          toolsets=None if capability else read_toolsets or None, deps=deps,
                          message_history=history, history_sink=history,
                          cancel_event=cancel_event, native_tools=native_mode,
                          fallback_model=fallback_model, usage_limits=usage_limits,
                          event_handler=None if capability else event_handler,
                          capability=capability, reasoning_effort=_effort))
    available: dict[str, MCPServerDef] = getattr(ctx, "mcp_servers", None) or {}
    missing = [n for n in wanted if n not in available]
    if missing:
        raise RuntimeError(f"unknown MCP servers: {missing}")
    try:
        from ..mcp import MCPUnavailable, run_with_mcp_servers

        return _finish(run_with_mcp_servers(output_type, system, prompt, model,
                                    {n: available[n] for n in wanted}, factory=MCP_FACTORY,
                                    session_id=getattr(ctx, 'run_id', None),
                                    usage_sink=getattr(ctx, 'token_usage', None),
                                    extra_toolsets=None if capability else read_toolsets,
                                    deps=deps,
                                    message_history=history, history_sink=history,
                                    cancel_event=cancel_event, fallback_model=fallback_model,
                                    usage_limits=usage_limits,
                                    event_handler=None if capability else event_handler,
                                    capability=capability, reasoning_effort=_effort))
    except MCPUnavailable as exc:
        _warn(ctx, f"mcp unavailable, continuing without tools: {exc}")
        return _finish(try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None),
                          toolsets=None if capability else read_toolsets or None, deps=deps,
                          message_history=history, history_sink=history,
                          cancel_event=cancel_event, native_tools=native_mode,
                          fallback_model=fallback_model, usage_limits=usage_limits,
                          event_handler=None if capability else event_handler,
                          capability=capability, reasoning_effort=_effort))
