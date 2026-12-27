"""Planner: task + workspace context -> typed Plan."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from .. import tools_fs
from ..config import DEFAULT_SYSTEM_PROMPTS
from ..models import Plan
from ..observability import span
from .base import AgentContext, run_agent_llm

_Kind = Literal["bugfix", "feature", "refactor", "docs", "chore"]

_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bugfix", (r"\bbugfix\b", r"\bbug\b", r"\bfix\b", r"\bfixed\b", r"\bcrash", r"\bbroken\b",
                r"\bexception\b", r"\bregression\b", r"\berror\b", r"non funziona",
                r"si rompe", r"\w+ fails\b")),
    ("docs", (r"\bdocumentation\b", r"\bdocs?\b", r"\breadme\b", r"documenta")),
    ("refactor", (r"\brefactor", r"\brename\b", r"\bcleanup\b", r"restructur")),
    ("chore", (r"\bbump\b", r"aggiorna (le )?dipendenze", r"\bci\b", r"\brelease\b", r"\bdeps?\b")),
)


def classify_task(task: str) -> str:
    """Deterministic keyword classification (no-model fallback + run-start default)."""
    text = (task or "").lower()
    for kind, patterns in _KEYWORDS:
        if any(re.search(p, text) for p in patterns):
            return kind
    return "feature"


class _PlanLLM(BaseModel):
    summary: str
    kind: _Kind = "feature"
    steps: list[str] = Field(default_factory=list)
    files_to_touch: list[str] = Field(default_factory=list)


def make_plan(ctx: AgentContext) -> Plan:
    with span("agent.planner", run_id=ctx.run_id):
        files = []
        try:
            files = tools_fs.list_files(ctx.ws)[:50]
        except Exception:
            files = []
        pack = getattr(ctx, "context_pack", "") or ""
        listing = pack if pack else "\n".join(files)
        prompt = (
            f"Task: {ctx.task}\n\nWorkspace files (up to 50):\n"
            + listing
            + "\n\nReturn a plan: summary, kind (one of: bugfix, feature, refactor, docs, chore), "
              "steps, files_to_touch."
        )
        digest = getattr(ctx, "memory_digest", "") or ""
        if digest:
            prompt += f"\n\nRecent project history:\n{digest}\nAvoid repeating approaches that failed recently."
        llm = run_agent_llm(ctx, _PlanLLM, prompt, DEFAULT_SYSTEM_PROMPTS["planner"])
        if llm is not None:
            return Plan(summary=llm.summary, kind=llm.kind, steps=llm.steps,
                        files_to_touch=llm.files_to_touch)
        # Deterministic fallback: no model configured.
        return Plan(
            summary=ctx.task.strip(),
            kind=classify_task(ctx.task),  # type: ignore[arg-type]
            steps=["Understand the request", "Implement the change", "Verify and review"],
            files_to_touch=[],
        )
