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
            starting_branch = tools_git.current_branch(ctx.ws)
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
            merge = _maybe_auto_merge(ctx, branch, starting_branch)
            if merge is not None:
                merge_commit, merged_into = merge
                if ctx.config.allow_push:
                    if merged_into in tools_git.DEFAULT_BRANCHES:
                        _warn(ctx, f"auto-merged into {merged_into} locally; "
                                   "pushing a default branch is refused")
                    else:
                        tools_git.push(ctx.ws, merged_into, allow_push=True)
                        pushed = True
                return IntegrationResult(committed=True, branch=branch, commit=commit,
                                         base_commit=base_commit, merged=True,
                                         merged_into=merged_into, merge_commit=merge_commit,
                                         pushed=pushed, pr_url="")
            if ctx.config.allow_push:
                tools_git.push(ctx.ws, branch, allow_push=True)
                pushed = True
            if ctx.config.open_pr:
                pr_url, pushed = _maybe_open_pr(ctx, branch, message, pushed)
            return IntegrationResult(committed=True, branch=branch, commit=commit,
                                     base_commit=base_commit, pushed=pushed, pr_url=pr_url)
        except Exception as exc:
            return IntegrationResult(committed=False, branch=branch, error=str(exc))


_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}


def _maybe_auto_merge(ctx: AgentContext, branch: str,
                      starting_branch: str) -> tuple[str, str] | None:
    """Merge the task branch into its base when project policy allows.

    Returns (merge_commit, merged_into) or None when not eligible:
    policy off, risk unknown, risk above threshold, or the target would
    be an implicitly-assumed default branch. Merge errors raise (the
    caller fails integration with the branch preserved).
    """
    threshold = getattr(ctx, "auto_merge_below", "off") or "off"
    risk = getattr(ctx, "risk", "unknown")
    if threshold == "off" or risk not in _RISK_ORDER:
        return None
    if _RISK_ORDER[risk] > _RISK_ORDER[threshold]:
        return None
    eff_base = (getattr(ctx, "base_branch", "") or "").strip()
    into = eff_base or starting_branch
    if not eff_base and into in tools_git.DEFAULT_BRANCHES:
        return None  # never auto-merge into an assumed main/master
    if into == branch:
        return None
    message = f"Merge {branch} (dev-swarm run {ctx.run_id})"
    commit = tools_git.merge_branch(ctx.ws, branch, into, message)
    return commit, into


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
