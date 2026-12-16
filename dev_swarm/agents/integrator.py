"""Integrator: the ONLY role that performs git mutations."""

from __future__ import annotations

from .. import tools_git
from ..models import IntegrationResult
from ..observability import span
from .base import AgentContext, _warn


def integrate(ctx: AgentContext) -> IntegrationResult:
    with span("agent.integrator", run_id=ctx.run_id):
        branch = tools_git.task_branch_name(ctx.run_id, ctx.task)
        try:
            tools_git.create_branch(ctx.ws, branch)
            message = f"agent({ctx.run_id}): {ctx.task.strip()[:72]}"
            commit = tools_git.commit_all(ctx.ws, message)
            pushed = False
            pr_url = ""
            if ctx.config.allow_push:
                tools_git.push(ctx.ws, branch, allow_push=True)
                pushed = True
            if ctx.config.open_pr:
                pr_url, pushed = _maybe_open_pr(ctx, branch, message, pushed)
            return IntegrationResult(committed=True, branch=branch, commit=commit,
                                     pushed=pushed, pr_url=pr_url)
        except Exception as exc:
            return IntegrationResult(committed=False, branch=branch, error=str(exc))


def _maybe_open_pr(ctx: AgentContext, branch: str, title: str, pushed: bool) -> tuple[str, bool]:
    """Best-effort PR publication. Never fails the commit; problems become warnings."""
    if not ctx.config.allow_push:
        _warn(ctx, "open_pr requested but push is disabled; skipping PR creation")
        return "", pushed
    try:
        if not tools_git.has_remote(ctx.ws, "origin"):
            _warn(ctx, "open_pr requested but no 'origin' remote is configured; skipping PR creation")
            return "", pushed
        if tools_git.find_pr_cli() is None:
            _warn(ctx, "open_pr requested but neither gh nor glab is installed; skipping PR creation")
            return "", pushed
        if not pushed:
            tools_git.push(ctx.ws, branch, allow_push=True)
            pushed = True
        body = (f"Created by dev-swarm run `{ctx.run_id}`.\n\n"
                f"Task: {ctx.task}\nBranch: `{branch}`\n")
        url = tools_git.create_pr(ctx.ws, branch, title, body)
        return url, pushed
    except Exception as exc:
        _warn(ctx, f"pr creation failed (branch is committed locally): {exc}")
        return "", pushed
