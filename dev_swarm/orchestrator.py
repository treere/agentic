"""Deterministic orchestrator: PLAN -> IMPLEMENT -> TEST -> REVIEW -> INTEGRATE."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from . import tools_git
from .agents import coder, integrator, planner, reviewer, tester
from .agents.base import AgentContext
from .models import (
    CodeChange,
    IntegrationResult,
    Phase,
    Plan,
    ReviewVerdict,
    RunConfig,
    RunResult,
    TestReport,
)
from .observability import event, span
from .workspace import Workspace


class WorkspaceBusyError(RuntimeError):
    pass


@dataclass
class Roles:
    plan: Callable[[AgentContext], Plan] = field(default=lambda ctx: planner.make_plan(ctx))
    code: Callable[[AgentContext, Plan, str], CodeChange] = field(
        default=lambda ctx, plan, fb: coder.apply_changes(ctx, plan, fb)
    )
    test: Callable[[AgentContext], TestReport] = field(default=lambda ctx: tester.run_tests(ctx))
    review: Callable[[AgentContext, Plan, CodeChange, TestReport], ReviewVerdict] = field(
        default=lambda ctx, p, c, r: reviewer.review(ctx, p, c, r)
    )
    integrate: Callable[[AgentContext], IntegrationResult] = field(
        default=lambda ctx: integrator.integrate(ctx)
    )


def _lock_path(ws: Workspace) -> Path:
    import hashlib
    import tempfile
    from pathlib import Path as _P

    digest = hashlib.sha1(str(ws.root).encode()).hexdigest()[:16]
    return _P(tempfile.gettempdir()) / f"dev_swarm_{digest}.lock"


def _lock(ws: Workspace) -> None:
    import os

    try:
        fd = os.open(str(_lock_path(ws)), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError:
        raise WorkspaceBusyError(f"workspace busy: {ws.root}")


def _unlock(ws: Workspace) -> None:
    try:
        _lock_path(ws).unlink(missing_ok=True)
    except Exception:
        pass


def run_orchestration(
    task: str, workspace_dir: str, config: RunConfig, run_id: str | None = None,
    roles: Roles | None = None,
) -> RunResult:
    roles = roles or Roles()
    result = RunResult(task=task, workspace_dir=str(workspace_dir))
    if run_id:
        result.run_id = run_id
    ws = Workspace(workspace_dir)
    if not ws.is_git_repo():
        raise ValueError(f"not a git repository: {ws.root}")
    try:
        _lock(ws)
    except WorkspaceBusyError as exc:
        result.outcome = "FAILED"
        result.error = str(exc)
        return result

    ctx = AgentContext(ws=ws, config=config, run_id=result.run_id, task=task)
    history: list[str] = []

    def go(phase: Phase) -> None:
        history.append(phase.value)
        event(result.run_id, "phase", phase=phase.value, iteration=result.iterations)

    try:
        with span("run", run_id=result.run_id, task=task[:120]):
            go(Phase.PLAN)
            try:
                result.plan = roles.plan(ctx)
            except Exception as exc:
                return _fail(result, history, f"planner failed: {exc}")
            if not result.plan:
                return _fail(result, history, "planner produced no plan")

            feedback = ""
            change: CodeChange | None = None
            for attempt in range(config.max_iterations + 1):
                result.iterations = attempt
                go(Phase.IMPLEMENT)
                try:
                    change = roles.code(ctx, result.plan, feedback)
                except Exception as exc:
                    feedback = f"coder failed: {exc}"
                    continue
                go(Phase.TEST)
                try:
                    result.test_report = roles.test(ctx)
                except Exception as exc:
                    result.test_report = TestReport(passed=False, error=f"tester crashed: {exc}")
                if not result.test_report.passed:
                    feedback = result.test_report.error or result.test_report.output_tail[-500:]
                    if attempt >= config.max_iterations:
                        return _fail(result, history, f"verification failed: {feedback[:300]}")
                    continue
                go(Phase.REVIEW)
                try:
                    result.review = roles.review(ctx, result.plan, change, result.test_report)
                except Exception as exc:
                    feedback = f"reviewer crashed: {exc}"
                    if attempt >= config.max_iterations:
                        return _fail(result, history, feedback)
                    continue
                if result.review.approved:
                    break
                feedback = result.review.comments or "; ".join(result.review.requested_changes)
                if attempt >= config.max_iterations:
                    return _fail(result, history, f"review rejected: {feedback[:300]}")
            else:
                return _fail(result, history, "retry budget exhausted")

            go(Phase.INTEGRATE)
            try:
                result.integration = roles.integrate(ctx)
            except Exception as exc:
                result.integration = IntegrationResult(error=str(exc))
            if not result.integration or not result.integration.committed:
                err = (result.integration.error if result.integration else "no result")
                return _fail(result, history, f"integration failed: {err[:300]}")

            # Definition of done: plan + passed tests + approval + commit.
            if not (result.plan and result.test_report and result.test_report.passed
                    and result.review and result.review.approved
                    and result.integration.committed):
                return _fail(result, history, "definition of done not met")
            result.outcome = "DONE"
            result.phase = Phase.DONE
            result.phase_history = [*history, Phase.DONE.value]
            event(result.run_id, "done", branch=result.integration.branch, commit=result.integration.commit)
            return result
    finally:
        _unlock(ws)


def _fail(result: RunResult, history: list[str], error: str) -> RunResult:
    result.outcome = "FAILED"
    result.phase = Phase.FAILED
    result.phase_history = [*history, Phase.FAILED.value]
    result.error = error
    try:
        current = tools_git.status(Workspace(result.workspace_dir))
        if current:
            result.error += f" | git status: {current[:200]}"
    except Exception:
        pass
    event(result.run_id, "failed", error=error[:300])
    return result
