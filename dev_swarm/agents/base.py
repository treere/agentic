"""Shared agent context + optional pydantic-ai LLM call with safe fallback."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, TypeVar

from ..config import StepDef
from ..models import RunConfig
from ..workspace import Workspace

if TYPE_CHECKING:
    from ..config import AgentDef

T = TypeVar("T")


@dataclass
class AgentContext:
    ws: Workspace
    config: RunConfig
    run_id: str
    task: str
    agent_def: AgentDef | None = None
    cancel: threading.Event | None = None
    step: StepDef | None = None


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


def try_llm(output_type: type[T], system: str, prompt: str, model: str | None) -> T | None:
    """Try a real pydantic-ai call. Returns None when unavailable (no model/package/key)."""
    if not model:
        return None
    try:
        from pydantic_ai import Agent  # type: ignore

        agent: Agent[None, T] = Agent(model, output_type=output_type, system_prompt=system)  # type: ignore[arg-type]
        return agent.run_sync(prompt).output
    except Exception:
        return None
