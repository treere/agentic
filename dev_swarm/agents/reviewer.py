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
        test_files = [f for f in change.changed_files
                      if "test" in f.lower() and f.lower().endswith((".py", ".js", ".ts"))]
        if test_files:
            # Tests are append-only: new tests may be added, but existing test
            # lines must not be modified or deleted (anti-cheat: rewriting tests
            # to fit the code instead of fixing the code).
            try:
                touched = tools_git.diff_has_deletions(ctx.ws, test_files)
            except Exception:
                touched = True  # fail closed when the diff cannot be inspected
            if touched:
                return ReviewVerdict(
                    approved=False,
                    comments=("change modifies or deletes existing test lines "
                              f"({', '.join(test_files)}); tests are append-only — "
                              "add new tests, do not rewrite existing ones"),
                    requested_changes=["restore existing tests; only add new ones"],
                )
        prompt = (
            f"Task: {ctx.task}\nPlan: {plan.summary}\nChanged: {change.changed_files}\n"
            f"Diff stat:\n{diff}\nStatus:\n{dirty}\nTest output:\n{report.output_tail[-2000:]}\n"
            "Approve only if the change is minimal and verified. "
            "Test files may only gain new tests: reject any change that modifies "
            "or deletes existing test lines."
        )
        extra = getattr(ctx, "extra_context", "") or ""
        if extra:
            prompt += f"\nOther recent step outputs:\n{extra}"
        llm = run_agent_llm(ctx, _ReviewLLM, prompt, DEFAULT_SYSTEM_PROMPTS["reviewer"])
        if llm is not None:
            return ReviewVerdict(approved=llm.approved, comments=llm.comments)
        if "nothing to commit" in dirty and not diff and not change.changed_files:
            return ReviewVerdict(approved=False, comments="no changes to review")
        return ReviewVerdict(approved=True, comments="verification passed; change looks minimal")
