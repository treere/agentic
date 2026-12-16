"""Reviewer: read-only. Diff + test report -> approve/reject verdict."""

from __future__ import annotations

from pydantic import BaseModel

from .. import tools_git
from ..config import DEFAULT_SYSTEM_PROMPTS
from ..models import CodeChange, Plan, ReviewVerdict, TestReport
from ..observability import span
from .base import AgentContext, run_agent_llm


class _ReviewLLM(BaseModel):
    approved: bool
    comments: str = ""


def review(
    ctx: AgentContext, plan: Plan, change: CodeChange, report: TestReport
) -> ReviewVerdict:
    """Read-only by construction: only status/diff reads, no write/git tools."""
    with span("agent.reviewer", run_id=ctx.run_id):
        try:
            diff = tools_git.diff_stat(ctx.ws)
            dirty = tools_git.status(ctx.ws)
        except Exception as exc:
            return ReviewVerdict(approved=False, comments=f"cannot inspect diff: {exc}")
        if not report.passed:
            return ReviewVerdict(
                approved=False,
                comments=f"verification did not pass: {report.error or report.command}",
                requested_changes=["make verification pass"],
            )
        prompt = (
            f"Task: {ctx.task}\nPlan: {plan.summary}\nChanged: {change.changed_files}\n"
            f"Diff stat:\n{diff}\nStatus:\n{dirty}\nTest output:\n{report.output_tail[-2000:]}\n"
            "Approve only if the change is minimal and verified."
        )
        extra = getattr(ctx, "extra_context", "") or ""
        if extra:
            prompt += f"\nOther recent step outputs:\n{extra}"
        llm = run_agent_llm(ctx, _ReviewLLM, prompt, DEFAULT_SYSTEM_PROMPTS["reviewer"])
        if llm is not None:
            return ReviewVerdict(approved=llm.approved, comments=llm.comments)
        if "nothing to commit" in dirty and not diff and not change.changed_files:
            return ReviewVerdict(approved=False, comments="no changes to review")
        if any("test" in f.lower() and f.lower().endswith((".py", ".js", ".ts")) for f in change.changed_files):
            return ReviewVerdict(approved=False, comments="change touches test files; verify intent",
                                 requested_changes=["confirm test edits are intentional"])
        return ReviewVerdict(approved=True, comments="verification passed; change looks minimal")
