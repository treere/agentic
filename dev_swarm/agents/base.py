"""Shared agent context + optional pydantic-ai LLM call with safe fallback."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypeVar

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


def try_llm(output_type: type[T], system: str, prompt: str, model: str | None,
            session_id: str | None = None, usage_sink: list | None = None) -> T | None:
    """Try a real pydantic-ai call. Returns None when unavailable (no model/package/key).

    Explicit misconfiguration (ModelConfigError) always propagates: a wrongly
    configured model must fail loudly, never silently fall back to heuristics.
    Custom endpoints use the text+parse path (no tool calling).
    When usage_sink is given, reported (input, output) tokens are appended.
    """
    if not model:
        return None
    from ..llm import ModelConfigError, build_agent, is_custom, run_custom_text, usage_tuple

    try:
        if is_custom(model):
            return run_custom_text(output_type, system, prompt, model, session_id,
                                   usage_sink=usage_sink)
        result = build_agent(output_type, system, model, session_id=session_id).run_sync(prompt)
        if usage_sink is not None:
            u = usage_tuple(result)
            if u is not None:
                usage_sink.append(u)
        return result.output
    except ModelConfigError:
        raise
    except Exception:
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
    if not wanted:
        return try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None))
    from ..llm import is_custom

    if is_custom(model):
        _warn(ctx, "mcp tools need native tool calls, unsupported on custom endpoints; continuing without them")
        return try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None))
    available: dict[str, MCPServerDef] = getattr(ctx, "mcp_servers", None) or {}
    missing = [n for n in wanted if n not in available]
    if missing:
        raise RuntimeError(f"unknown MCP servers: {missing}")
    try:
        from ..mcp import MCPUnavailable, run_with_mcp_servers

        return run_with_mcp_servers(output_type, system, prompt, model,
                                    {n: available[n] for n in wanted}, factory=MCP_FACTORY,
                                    session_id=getattr(ctx, 'run_id', None),
                                    usage_sink=getattr(ctx, 'token_usage', None))
    except MCPUnavailable as exc:
        _warn(ctx, f"mcp unavailable, continuing without tools: {exc}")
        return try_llm(output_type, system, prompt, model, session_id=getattr(ctx, 'run_id', None),
                          usage_sink=getattr(ctx, 'token_usage', None))
