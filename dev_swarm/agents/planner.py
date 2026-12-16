"""Planner: task + workspace context -> typed Plan."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .. import tools_fs
from ..config import DEFAULT_SYSTEM_PROMPTS
from ..models import Plan
from ..observability import span
from .base import AgentContext, run_agent_llm


class _PlanLLM(BaseModel):
    summary: str
    steps: list[str] = Field(default_factory=list)
    files_to_touch: list[str] = Field(default_factory=list)


def make_plan(ctx: AgentContext) -> Plan:
    with span("agent.planner", run_id=ctx.run_id):
        files = []
        try:
            files = tools_fs.list_files(ctx.ws)[:50]
        except Exception:
            files = []
        prompt = (
            f"Task: {ctx.task}\n\nWorkspace files (up to 50):\n"
            + "\n".join(files)
            + "\n\nReturn a plan: summary, steps, files_to_touch."
        )
        digest = getattr(ctx, "memory_digest", "") or ""
        if digest:
            prompt += f"\n\nRecent project history:\n{digest}\nAvoid repeating approaches that failed recently."
        llm = run_agent_llm(ctx, _PlanLLM, prompt, DEFAULT_SYSTEM_PROMPTS["planner"])
        if llm is not None:
            return Plan(summary=llm.summary, steps=llm.steps, files_to_touch=llm.files_to_touch)
        # Deterministic fallback: no model configured.
        return Plan(
            summary=ctx.task.strip(),
            steps=["Understand the request", "Implement the change", "Verify and review"],
            files_to_touch=[],
        )
