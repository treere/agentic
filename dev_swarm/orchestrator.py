"""Pipeline interpreter: executes configured steps instead of a hardcoded flow."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from . import tools_cmd, tools_git
from .agents import coder, integrator, planner, reviewer, tester
from .agents.base import AgentContext
from .config import REQUIRED_TOOLS, PipelineConfig, StepDef, load_pipeline, resolve_pipeline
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

ROLE_PHASE = {
    "planner": "plan", "coder": "implement", "tester": "test",
    "reviewer": "review", "integrator": "integrate",
}
FAIL_PREFIX = {
    "planner": "planner failed", "coder": "implement failed", "tester": "verification failed",
    "reviewer": "review rejected", "integrator": "integration failed",
}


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


@dataclass
class StepOutcome:
    ok: bool
    feedback: str = ""
    fail_prefix: str = "step failed"
    cancelled: bool = False


@dataclass
class _RunContext:
    plan: Plan | None = None
    change: CodeChange | None = None
    report: TestReport | None = None
    verdict: ReviewVerdict | None = None
    feedback: str = ""
    verified: bool = False  # set by any passing verifying step (tester or verify=true command)


def _lock(ws: Workspace) -> None:
    import hashlib
    import tempfile
    from pathlib import Path as _P

    digest = hashlib.sha1(str(ws.root).encode()).hexdigest()[:16]
    path = _P(tempfile.gettempdir()) / f"dev_swarm_{digest}.lock"
    try:
        import os

        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, str(os.getpid()).encode())
        finally:
            os.close(fd)
    except FileExistsError:
        raise WorkspaceBusyError(f"workspace busy: {ws.root}")


def _unlock(ws: Workspace) -> None:
    import hashlib
    import tempfile
    from pathlib import Path as _P

    digest = hashlib.sha1(str(ws.root).encode()).hexdigest()[:16]
    try:
        (_P(tempfile.gettempdir()) / f"dev_swarm_{digest}.lock").unlink(missing_ok=True)
    except Exception:
        pass


def _agent_ctx(base: AgentContext, pipeline: PipelineConfig, agent_name: str) -> AgentContext:
    base.agent_def = pipeline.agent(agent_name)
    return base


def _check_tools(agent_name: str, role: str, pipeline: PipelineConfig) -> str | None:
    """Return an error message if the agent lacks tools its role needs."""
    have = set(pipeline.agent(agent_name).resolved_tools())
    missing = [t for t in REQUIRED_TOOLS.get(role, ()) if t not in have]
    if missing:
        return f"agent {agent_name!r} lacks required tool(s) {missing} for role {role!r}"
    return None


def _run_agent_step(
    role: str, agent_name: str, ctx: AgentContext, run_ctx: _RunContext,
    result: RunResult, roles: Roles, pipeline: PipelineConfig,
) -> StepOutcome:
    prefix = FAIL_PREFIX[role]
    if (err := _check_tools(agent_name, role, pipeline)) is not None:
        return StepOutcome(ok=False, feedback=err, fail_prefix=prefix)
    _agent_ctx(ctx, pipeline, agent_name)
    if role == "planner":
        try:
            plan = roles.plan(ctx)
        except Exception as exc:
            return StepOutcome(ok=False, feedback=f"planner failed: {exc}", fail_prefix=prefix)
        if plan is None:
            return StepOutcome(ok=False, feedback="planner produced no plan", fail_prefix=prefix)
        run_ctx.plan = plan
        result.plan = plan
        return StepOutcome(ok=True)
    if role == "coder":
        if run_ctx.plan is None:
            return StepOutcome(ok=False, feedback="no plan available (run a planner step first)", fail_prefix=prefix)
        try:
            run_ctx.change = roles.code(ctx, run_ctx.plan, run_ctx.feedback)
        except Exception as exc:
            return StepOutcome(ok=False, feedback=f"coder failed: {exc}", fail_prefix=prefix)
        return StepOutcome(ok=True)
    if role == "tester":
        try:
            report = roles.test(ctx)
        except Exception as exc:
            report = TestReport(passed=False, error=f"tester crashed: {exc}")
        run_ctx.report = report
        result.test_report = report
        if report.passed:
            run_ctx.verified = True
            return StepOutcome(ok=True)
        return StepOutcome(ok=False, feedback=report.error or report.output_tail[-500:] or "tests failed",
                           fail_prefix=prefix)
    if role == "reviewer":
        if run_ctx.plan is None or run_ctx.change is None or run_ctx.report is None:
            return StepOutcome(ok=False, feedback="nothing to review yet (need plan, change, and test report)",
                               fail_prefix=prefix)
        try:
            verdict = roles.review(ctx, run_ctx.plan, run_ctx.change, run_ctx.report)
        except Exception as exc:
            return StepOutcome(ok=False, feedback=f"reviewer crashed: {exc}", fail_prefix=prefix)
        run_ctx.verdict = verdict
        result.review = verdict
        if verdict.approved:
            return StepOutcome(ok=True)
        return StepOutcome(ok=False,
                           feedback=verdict.comments or "; ".join(verdict.requested_changes) or "rejected",
                           fail_prefix=prefix)
    if role == "integrator":
        try:
            integration = roles.integrate(ctx)
        except Exception as exc:
            integration = IntegrationResult(error=str(exc))
        result.integration = integration
        if integration.committed:
            return StepOutcome(ok=True)
        return StepOutcome(ok=False, feedback=integration.error or "nothing committed", fail_prefix=prefix)
    return StepOutcome(ok=False, feedback=f"unknown role {role!r}", fail_prefix=prefix)


def _run_command_step(ctx: AgentContext, step: StepDef, run_ctx: _RunContext) -> StepOutcome:
    res = tools_cmd.run_command(ctx.ws, step.argv, timeout=ctx.config.command_timeout,
                                cancel=getattr(ctx, "cancel", None))
    if res.cancelled:
        return StepOutcome(ok=False, feedback="cancelled by operator", cancelled=True)
    if res.timed_out:
        return StepOutcome(ok=False, feedback=f"command timed out: {' '.join(step.argv)}",
                           fail_prefix=f"command step {step.name!r} failed")
    if res.exit_code != 0:
        tail = (res.stderr or res.stdout)[-1000:]
        return StepOutcome(ok=False, feedback=f"exit {res.exit_code}: {tail}",
                           fail_prefix=f"command step {step.name!r} failed")
    if step.verify:
        run_ctx.verified = True
    return StepOutcome(ok=True)


def _step_phase(step: StepDef, pipeline: PipelineConfig) -> str:
    if step.phase:
        return step.phase
    agent = step.agent_name()
    if agent:
        return ROLE_PHASE.get(pipeline.agent(agent).role, "implement")
    return "command" if step.uses == "command" else "failed"


def _check_done(result: RunResult, pipeline: PipelineConfig, run_ctx: _RunContext) -> str | None:
    """Return an unmet-criteria message, or None when the run may complete."""
    dw = pipeline.done_when
    unmet = []
    if dw.plan and result.plan is None:
        unmet.append("plan")
    if dw.tests_passed and not (run_ctx.verified or (result.test_report and result.test_report.passed)):
        unmet.append("tests_passed")
    if dw.approved and not (result.review and result.review.approved):
        unmet.append("approved")
    if dw.committed and not (result.integration and result.integration.committed):
        unmet.append("committed")
    if unmet:
        return "definition of done not met: " + ", ".join(unmet)
    return None


def run_pipeline(
    task: str, workspace_dir: str, config: RunConfig, pipeline: PipelineConfig,
    run_id: str | None = None, roles: Roles | None = None,
    cancel: threading.Event | None = None, pipeline_source: str = "",
) -> RunResult:
    roles = roles or Roles()
    result = RunResult(task=task, workspace_dir=str(workspace_dir))
    if run_id:
        result.run_id = run_id
    result.pipeline_source = pipeline_source
    result.warnings = list(pipeline.warnings)
    if (waived := pipeline.done_when.waived()):
        result.warnings.append(f"done_when waived: {', '.join(waived)}")
    ws = Workspace(workspace_dir)
    if not ws.is_git_repo():
        raise ValueError(f"not a git repository: {ws.root}")
    try:
        _lock(ws)
    except WorkspaceBusyError as exc:
        result.outcome = "FAILED"
        result.error = str(exc)
        return result

    by_name = {s.name: i for i, s in enumerate(pipeline.steps)}
    run_ctx = _RunContext()
    history: list[str] = []

    def go(phase: str) -> None:
        history.append(phase)
        event(result.run_id, "phase", phase=phase, iteration=result.iterations)

    try:
        with span("run", run_id=result.run_id, task=task[:120]):
            idx = 0
            jumps_total = 0
            step_jumps: dict[str, int] = {}
            while idx < len(pipeline.steps):
                if cancel is not None and cancel.is_set():
                    return _cancelled(result, history)
                step = pipeline.steps[idx]
                ctx = AgentContext(ws=ws, config=config, run_id=result.run_id, task=task, cancel=cancel,
                                   step=step, mcp_servers=pipeline.mcp.servers)
                go(_step_phase(step, pipeline))
                if step.uses == "fail":
                    outcome = StepOutcome(ok=False, feedback=step.message or "aborted by pipeline",
                                          fail_prefix=f"step {step.name!r} failed")
                elif step.uses == "command":
                    outcome = _run_command_step(ctx, step, run_ctx)
                else:
                    agent_name = step.agent_name() or ""
                    try:
                        role = pipeline.agent(agent_name).role
                    except KeyError:
                        return _fail(result, history, f"step {step.name!r} uses unknown agent {agent_name!r}")
                    outcome = _run_agent_step(role, agent_name, ctx, run_ctx, result, roles, pipeline)
                if outcome.ok:
                    run_ctx.feedback = ""
                    for w in ctx.runtime_warnings:
                        if w not in result.warnings:
                            result.warnings.append(w)
                    idx += 1
                    continue
                # cancellation cuts through retry/failure handling
                if outcome.cancelled or (cancel is not None and cancel.is_set()):
                    return _cancelled(result, history)
                # failure: route or abort
                run_ctx.feedback = outcome.feedback
                for w in ctx.runtime_warnings:
                    if w not in result.warnings:
                        result.warnings.append(w)
                budget = step.retry if step.retry is not None else config.max_iterations
                if (step.on_fail == "abort" or step_jumps.get(step.name, 0) >= budget
                        or jumps_total >= config.max_iterations):
                    return _fail(result, history, f"{outcome.fail_prefix}: {outcome.feedback}"[:500])
                step_jumps[step.name] = step_jumps.get(step.name, 0) + 1
                jumps_total += 1
                result.iterations = jumps_total
                target = step.retry_from or step.name
                if target not in by_name:
                    return _fail(result, history, f"step {step.name!r} retries from unknown step {target!r}")
                event(result.run_id, "retry", step=step.name, target=target, feedback=outcome.feedback[:200])
                idx = by_name[target]
            if (unmet := _check_done(result, pipeline, run_ctx)) is not None:
                return _fail(result, history, unmet)
            result.outcome = "DONE"
            result.phase = Phase.DONE
            result.phase_history = [*history, Phase.DONE.value]
            event(result.run_id, "done",
                  branch=result.integration.branch if result.integration else "",
                  commit=result.integration.commit if result.integration else "")
            return result
    finally:
        _unlock(ws)


def run_orchestration(
    task: str, workspace_dir: str, config: RunConfig, run_id: str | None = None,
    roles: Roles | None = None, pipeline: PipelineConfig | None = None,
    cancel: threading.Event | None = None, pipeline_source: str = "",
) -> RunResult:
    if pipeline is None:
        pipeline, resolved = resolve_pipeline(None, workspace_dir)
        pipeline_source = pipeline_source or resolved
    return run_pipeline(task, workspace_dir, config, pipeline, run_id=run_id, roles=roles,
                        cancel=cancel, pipeline_source=pipeline_source)


def _cancelled(result: RunResult, history: list[str]) -> RunResult:
    result.outcome = "CANCELLED"
    result.phase = Phase.CANCELLED
    result.phase_history = [*history, Phase.CANCELLED.value]
    note = "cancelled by operator"
    try:
        ws = Workspace(result.workspace_dir)
        dirty = tools_git.status(ws)
        branch = tools_git.current_branch(ws)
        if dirty:
            note += f" | uncommitted changes left on branch {branch!r}"
        else:
            note += f" | workspace clean on branch {branch!r}"
    except Exception:
        pass
    result.error = note
    event(result.run_id, "cancelled", error=note[:300])
    return result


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
