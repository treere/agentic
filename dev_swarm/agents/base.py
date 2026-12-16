"""Shared agent context + optional pydantic-ai LLM call with safe fallback."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeVar

from ..models import RunConfig
from ..workspace import Workspace

T = TypeVar("T")


@dataclass
class AgentContext:
    ws: Workspace
    config: RunConfig
    run_id: str
    task: str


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
