"""Coder: plan + feedback -> applies changes via workspace tools."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .. import tools_fs
from ..config import DEFAULT_SYSTEM_PROMPTS
from ..models import CodeChange, Plan
from ..observability import span
from .base import AgentContext, resolve_model, resolve_prompt, try_llm


class _CoderLLM(BaseModel):
    summary: str
    files: dict[str, str] = Field(default_factory=dict)


def apply_changes(ctx: AgentContext, plan: Plan, feedback: str = "") -> CodeChange:
    with span("agent.coder", run_id=ctx.run_id, feedback=bool(feedback)):
        prompt = (
            f"Task: {ctx.task}\nPlan: {plan.summary}\nSteps: {plan.steps}\n"
            f"Feedback from previous attempt: {feedback or 'none'}\n"
            "Return new/updated file contents as a {relative_path: content} mapping."
        )
        llm = try_llm(
            _CoderLLM,
            resolve_prompt(ctx, DEFAULT_SYSTEM_PROMPTS["coder"]),
            prompt,
            resolve_model(ctx),
        )
        if llm is not None and llm.files:
            changed = [tools_fs.write_file(ctx.ws, p, c) for p, c in llm.files.items()]
            return CodeChange(summary=llm.summary, changed_files=changed)
        # Fallback without a model: record the task trail so the run is observable.
        rel = "AGENT_RUN.md"
        previous = ""
        if (ctx.ws.root / rel).exists():
            try:
                previous = tools_fs.read_file(ctx.ws, rel)
            except Exception:
                previous = ""
        entry = f"\n\n## {ctx.run_id}\nTask: {ctx.task}\nPlan: {plan.summary}\n"
        if feedback:
            entry += f"Feedback addressed: {feedback}\n"
        changed = [tools_fs.write_file(ctx.ws, rel, (previous + entry).lstrip())]
        return CodeChange(summary=f"Recorded run {ctx.run_id}", changed_files=changed)
