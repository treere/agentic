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
            existed = tools_git.branch_exists(ctx.ws, branch)
            tools_git.create_branch(ctx.ws, branch)
            message = f"agent({ctx.run_id}): {ctx.task.strip()[:72]}"
            head_before = tools_git.head_commit(ctx.ws)
            # Retry after a failed push: this run's commit already sits on
            # the branch; reuse it instead of failing on a clean tree. Only
            # when the branch carries commits beyond its merge-base with a
            # default branch — a merely pre-created empty branch (tip ==
            # merge-base) has nothing to reuse and must fail as before.
            reuse_base = ""
            if existed and not tools_git.status(ctx.ws):
                for ref in tools_git.DEFAULT_BRANCHES:
                    if tools_git.branch_exists(ctx.ws, ref):
                        mb = tools_git.merge_base(ctx.ws, ref, branch)
                        if mb and mb != head_before:
                            reuse_base = mb
                        break
            if reuse_base:
                commit = head_before
                base_commit = reuse_base
            else:
                commit = tools_git.commit_all(ctx.ws, message)
                base_commit = head_before
            pushed = False
            pr_url = ""
            if ctx.config.allow_push:
                tools_git.push(ctx.ws, branch, allow_push=True)
                pushed = True
            if ctx.config.open_pr:
                pr_url, pushed = _maybe_open_pr(ctx, branch, message, pushed)
            return IntegrationResult(committed=True, branch=branch, commit=commit,
                                     base_commit=base_commit, pushed=pushed, pr_url=pr_url)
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
