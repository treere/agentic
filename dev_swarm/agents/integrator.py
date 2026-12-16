"""Integrator: the ONLY role that performs git mutations."""

from __future__ import annotations

from .. import tools_git
from ..models import IntegrationResult
from ..observability import span
from .base import AgentContext


def integrate(ctx: AgentContext) -> IntegrationResult:
    with span("agent.integrator", run_id=ctx.run_id):
        branch = tools_git.task_branch_name(ctx.run_id, ctx.task)
        try:
            tools_git.create_branch(ctx.ws, branch)
            message = f"agent({ctx.run_id}): {ctx.task.strip()[:72]}"
            commit = tools_git.commit_all(ctx.ws, message)
            pushed = False
            if ctx.config.allow_push:
                tools_git.push(ctx.ws, branch, allow_push=True)
                pushed = True
            return IntegrationResult(committed=True, branch=branch, commit=commit, pushed=pushed)
        except Exception as exc:
            return IntegrationResult(committed=False, branch=branch, error=str(exc))
