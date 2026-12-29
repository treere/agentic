"""Pipeline interpreter: executes configured steps instead of a hardcoded flow."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import tools_cmd, tools_fs, tools_git
from .agents import coder, integrator, planner, reviewer, tester
from .agents.base import AgentContext
from .config import REQUIRED_TOOLS, PipelineConfig, StepDef, effective_base_branch, effective_worktree, eval_when, load_pipeline, resolve_pipeline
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
from .events import (ApprovalEvent, BudgetWarningEvent, ClassifiedEvent, RiskAssessedEvent,
    StepStartedEvent,
                       RetryEvent,
                       StepEvent, StepSkippedEvent)
from .observability import event, redact, span
from pydantic_ai import UsageLimitExceeded

from .workspace import Workspace

ROLE_PHASE = {
    "planner": "plan", "coder": "implement", "tester": "test",
    "reviewer": "review", "integrator": "integrate",
}
FAIL_PREFIX = {
    "planner": "planner failed", "coder": "implement failed", "tester": "verification failed",
    "reviewer": "review rejected", "integrator": "integration failed",
}

# Context budgets (chars): bounded briefs, oldest dropped first.
ATTEMPT_DETAIL_CAP = 4000
CMD_TAIL_CAP = 2000
BRIEF_BUDGET = 6000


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
    budget_exceeded: bool = False


@dataclass
class AttemptRecord:
    """One executed step: structured, bounded, newest-first in briefs."""

    step: str
    kind: str  # agent role, "command", or "fail"
    ok: bool
    summary: str
    detail: str = ""


@dataclass
class _RunContext:
    plan: Plan | None = None
    change: CodeChange | None = None
    report: TestReport | None = None
    verdict: ReviewVerdict | None = None
    feedback: str = ""
    verified: bool = False  # set by any passing verifying step (tester or verify=true command)
    attempts: list[AttemptRecord] = field(default_factory=list)
    command_outputs: dict[str, str] = field(default_factory=dict)
    tokens_total: int = 0
    memory_digest: str = ""
    kind: str = "feature"  # classified task kind driving `when` routing
    histories: dict[str, list] = field(default_factory=dict)  # per-agent message histories
    failure_fingerprints: dict[str, str] = field(default_factory=dict)  # step -> last failure fingerprint
    failure_counts: dict[str, int] = field(default_factory=dict)  # step -> identical-failure streak
    risk: str = "unknown"  # assessed by reviewer; "unknown" until then
    pack: str = ""  # shared context pack built after planning


def _build_context_pack(ws: Workspace, files_to_touch: list[str]) -> str:
    """Bounded shared repo context: pruned file tree + declared files' contents."""
    parts: list[str] = []
    try:
        tree = tools_fs.list_files(ws)[:200]
    except Exception:
        tree = []
    if tree:
        parts.append("Repository files:\n" + "\n".join(tree)[:3000])
    for rel in (files_to_touch or [])[:5]:
        try:
            content = tools_fs.read_file(ws, rel)[:3000]
        except Exception:
            continue
        parts.append(f"--- {rel}\n{redact(content)}")
    return "\n\n".join(parts)[:8000]


def _trim_history(hist: list, max_turns: int = 20, keep_recent: int = 5,
                  tool_limit: int = 1000, keep_chars: int = 500) -> None:
    """Bound a per-agent stored history in place (see capability.compact_messages).

    Between-step counterpart of DevSwarmCapability.process_history: the
    capability compacts the view sent to the model on every request
    (including inside long tool loops); this windows the stored list that
    is handed to the next step call. max_turns <= 0 disables compaction.
    """
    if len(hist) < 4 or max_turns <= 0:
        return
    from .capability import compact_messages

    hist[:] = compact_messages(hist, max_turns, keep_recent, tool_limit, keep_chars)


def _stamp(result: RunResult) -> None:
    """Stamp finished_at at a terminal exit (durations must be real)."""
    from datetime import datetime, timezone

    result.finished_at = datetime.now(timezone.utc).isoformat()


_WT_CREATE_LOCK = threading.Lock()  # serializes git worktree creation across runs

# Held workspace locks: root -> (fd, file object). The OS releases an flock
# when the holding process dies however it dies, so a crash cannot leave a
# workspace locked forever (the old presence-file lock could).
_HELD_LOCKS: dict[str, object] = {}
_HELD_LOCKS_GUARD = threading.Lock()


def _lock_path(ws: Workspace):
    import hashlib
    import tempfile
    from pathlib import Path as _P

    digest = hashlib.sha1(str(ws.root).encode()).hexdigest()[:16]
    return _P(tempfile.gettempdir()) / f"dev_swarm_{digest}.lock"


def _lock(ws: Workspace) -> None:
    import os

    path = _lock_path(ws)
    key = str(ws.root)
    try:
        import fcntl
    except ImportError:  # off-Unix fallback: presence file, as before
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise WorkspaceBusyError(f"workspace busy: {ws.root}")
        with _HELD_LOCKS_GUARD:
            _HELD_LOCKS[key] = ("excl", fd)
        return
    try:
        f = open(path, "a+")
    except OSError as exc:
        # e.g. a foreign-owned pre-created lock file in /tmp: report busy,
        # don't crash the run with a raw PermissionError traceback.
        raise WorkspaceBusyError(f"workspace busy: {ws.root} ({exc})")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, OSError):
        f.close()
        raise WorkspaceBusyError(f"workspace busy: {ws.root}")
    with _HELD_LOCKS_GUARD:
        _HELD_LOCKS[key] = ("flock", f)


def _unlock(ws: Workspace) -> None:
    key = str(ws.root)
    with _HELD_LOCKS_GUARD:
        held = _HELD_LOCKS.pop(key, None)
    if held is None:
        return
    kind, obj = held  # type: ignore[misc]
    try:
        if kind == "flock":
            import fcntl

            fcntl.flock(obj.fileno(), fcntl.LOCK_UN)
            obj.close()
        else:
            import os

            os.close(obj)
            _lock_path(ws).unlink(missing_ok=True)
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


def _attempt(run_ctx: _RunContext, step: str, kind: str, ok: bool,
             summary: str, detail: str = "") -> None:
    """Append a bounded attempt record (secret-safe)."""
    run_ctx.attempts.append(AttemptRecord(step=step, kind=kind, ok=ok, summary=summary[:500],
                                          detail=redact(detail or "")[:ATTEMPT_DETAIL_CAP]))


def _run_agent_step(
    role: str, agent_name: str, ctx: AgentContext, run_ctx: _RunContext,
    result: RunResult, roles: Roles, pipeline: PipelineConfig, step_name: str,
) -> StepOutcome:
    prefix = FAIL_PREFIX[role]
    if (err := _check_tools(agent_name, role, pipeline)) is not None:
        _attempt(run_ctx, step_name, role, False, err)
        return StepOutcome(ok=False, feedback=err, fail_prefix=prefix)
    _agent_ctx(ctx, pipeline, agent_name)
    if role == "planner":
        try:
            plan = roles.plan(ctx)
        except UsageLimitExceeded as exc:
            _attempt(run_ctx, step_name, role, False, f"usage limit exceeded in model call: {exc}")
            return StepOutcome(ok=False, budget_exceeded=True,
                               feedback=f"usage limit exceeded in model call: {exc}",
                               fail_prefix="usage limit exceeded")
        except Exception as exc:
            _attempt(run_ctx, step_name, role, False, f"planner failed: {exc}", str(exc))
            return StepOutcome(ok=False, feedback=f"planner failed: {exc}", fail_prefix=prefix)
        if plan is None:
            _attempt(run_ctx, step_name, role, False, "planner produced no plan")
            return StepOutcome(ok=False, feedback="planner produced no plan", fail_prefix=prefix)
        run_ctx.plan = plan
        result.plan = plan
        if not run_ctx.pack:
            run_ctx.pack = _build_context_pack(ctx.ws, plan.files_to_touch)
        if getattr(ctx.config, "task_kind", "auto") == "auto" and plan.kind != run_ctx.kind:
            run_ctx.kind = plan.kind
            event(ctx.run_id, "classified", **ClassifiedEvent(task_kind=plan.kind, source="planner").model_dump(exclude_none=True))
        _attempt(run_ctx, step_name, role, True, "plan ready", plan.summary)
        return StepOutcome(ok=True)
    if role == "coder":
        if run_ctx.plan is None:
            _attempt(run_ctx, step_name, role, False, "no plan available (run a planner step first)")
            return StepOutcome(ok=False, feedback="no plan available (run a planner step first)", fail_prefix=prefix)
        try:
            run_ctx.change = roles.code(ctx, run_ctx.plan, build_coder_brief(run_ctx))
        except UsageLimitExceeded as exc:
            _attempt(run_ctx, step_name, role, False, f"usage limit exceeded in model call: {exc}")
            return StepOutcome(ok=False, budget_exceeded=True,
                               feedback=f"usage limit exceeded in model call: {exc}",
                               fail_prefix="usage limit exceeded")
        except Exception as exc:
            _attempt(run_ctx, step_name, role, False, f"coder failed: {exc}", str(exc))
            return StepOutcome(ok=False, feedback=f"coder failed: {exc}", fail_prefix=prefix)
        files = ", ".join(run_ctx.change.changed_files)
        run_ctx.verified = False  # code changed after any earlier passing test
        _attempt(run_ctx, step_name, role, True, f"changes applied: {files}", run_ctx.change.summary)
        return StepOutcome(ok=True)
    if role == "tester":
        try:
            report = roles.test(ctx)
        except UsageLimitExceeded as exc:
            _attempt(run_ctx, step_name, role, False, f"usage limit exceeded in model call: {exc}")
            return StepOutcome(ok=False, budget_exceeded=True,
                               feedback=f"usage limit exceeded in model call: {exc}",
                               fail_prefix="usage limit exceeded")
        except Exception as exc:
            report = TestReport(passed=False, error=f"tester crashed: {exc}")
        run_ctx.report = report
        result.test_report = report
        if report.passed:
            run_ctx.verified = True
            _attempt(run_ctx, step_name, role, True, f"tests passed: {report.command}", report.output_tail)
            return StepOutcome(ok=True)
        fb = report.error or report.output_tail[-500:] or "tests failed"
        _attempt(run_ctx, step_name, role, False, f"verification failed: {fb}",
                 f"{report.command}\nexit={report.exit_code}\n{report.error}\n{report.output_tail}")
        return StepOutcome(ok=False, feedback=fb, fail_prefix=prefix)
    if role == "reviewer":
        if run_ctx.plan is None or run_ctx.report is None:
            _attempt(run_ctx, step_name, role, False, "nothing to review yet (need plan and test report)")
            return StepOutcome(ok=False, feedback="nothing to review yet (need plan and test report)",
                               fail_prefix=prefix)
        if run_ctx.change is None:
            # Review-only pipeline: no coder ran; derive the change from git.
            run_ctx.change = reviewer.synthesize_change(ctx.ws)
        try:
            verdict = roles.review(ctx, run_ctx.plan, run_ctx.change, run_ctx.report)
        except UsageLimitExceeded as exc:
            _attempt(run_ctx, step_name, role, False, f"usage limit exceeded in model call: {exc}")
            return StepOutcome(ok=False, budget_exceeded=True,
                               feedback=f"usage limit exceeded in model call: {exc}",
                               fail_prefix="usage limit exceeded")
        except Exception as exc:
            _attempt(run_ctx, step_name, role, False, f"reviewer crashed: {exc}", str(exc))
            return StepOutcome(ok=False, feedback=f"reviewer crashed: {exc}", fail_prefix=prefix)
        run_ctx.verdict = verdict
        result.review = verdict
        run_ctx.risk = verdict.risk
        event(ctx.run_id, "risk_assessed",
              **RiskAssessedEvent(risk=verdict.risk, reason=verdict.risk_reason or "",
                                  signals=verdict.risk_signals).model_dump(exclude_none=True))
        detail = verdict.comments + ("\nRequested changes:\n- " + "\n- ".join(verdict.requested_changes) if verdict.requested_changes else "")
        if verdict.approved:
            _attempt(run_ctx, step_name, role, True, "review approved", detail)
            return StepOutcome(ok=True)
        fb = verdict.comments or "; ".join(verdict.requested_changes) or "rejected"
        _attempt(run_ctx, step_name, role, False, f"review rejected: {fb}", detail)
        return StepOutcome(ok=False, feedback=fb, fail_prefix=prefix)
    if role == "integrator":
        try:
            integration = roles.integrate(ctx)
        except Exception as exc:
            integration = IntegrationResult(error=str(exc))
        result.integration = integration
        if integration.committed:
            _attempt(run_ctx, step_name, role, True,
                     f"committed on {integration.branch}", integration.commit)
            return StepOutcome(ok=True)
        fb = integration.error or "nothing committed"
        _attempt(run_ctx, step_name, role, False, f"integration failed: {fb}", fb)
        return StepOutcome(ok=False, feedback=fb, fail_prefix=prefix)
    _attempt(run_ctx, step_name, role, False, f"unknown role {role!r}")
    return StepOutcome(ok=False, feedback=f"unknown role {role!r}", fail_prefix=prefix)


def _run_command_step(ctx: AgentContext, step: StepDef, run_ctx: _RunContext) -> StepOutcome:
    res = tools_cmd.run_command(ctx.ws, step.argv, timeout=ctx.config.command_timeout,
                                cancel=getattr(ctx, "cancel", None))
    tail = redact(((res.stderr or res.stdout) if res.exit_code or res.timed_out else (res.stdout or ""))[-CMD_TAIL_CAP:])
    if not res.cancelled:
        run_ctx.command_outputs[step.name] = tail or "(no output)"
    if res.cancelled:
        _attempt(run_ctx, step.name, "command", False, "cancelled by operator")
        return StepOutcome(ok=False, feedback="cancelled by operator", cancelled=True)
    if res.timed_out:
        fb = f"command timed out: {' '.join(step.argv)}"
        _attempt(run_ctx, step.name, "command", False, fb, tail)
        return StepOutcome(ok=False, feedback=fb,
                           fail_prefix=f"command step {step.name!r} failed")
    if res.exit_code != 0:
        fb = f"exit {res.exit_code}: {tail[-500:]}"
        _attempt(run_ctx, step.name, "command", False, fb, tail)
        return StepOutcome(ok=False, feedback=fb,
                           fail_prefix=f"command step {step.name!r} failed")
    if step.verify:
        run_ctx.verified = True
    _attempt(run_ctx, step.name, "command", True, f"exit 0: {' '.join(step.argv)}", tail)
    return StepOutcome(ok=True)


def _emit_step_event(run_id: str, step: StepDef, outcome: StepOutcome,
                     ctx: AgentContext, t0: float, role: str = "",
                     tokens: tuple[int, int] | None = None) -> None:
    """Record model + wall time for every executed step (analysis fuel)."""
    from .agents.base import resolve_model

    duration_ms = int((time.monotonic() - t0) * 1000)
    agent_name = step.agent_name()
    payload = StepEvent(
        step=step.name,
        step_kind=f"agent:{role}" if agent_name else step.uses,
        ok=outcome.ok,
        duration_ms=duration_ms,
        model=(resolve_model(ctx) or "heuristic") if agent_name else None,
        tokens_in=tokens[0] if tokens is not None else None,
        tokens_out=tokens[1] if tokens is not None else None,
        fallback=True if getattr(ctx, "fallback_used", False) else None,
    )
    event(run_id, "step", **payload.model_dump(exclude_none=True))


def build_coder_brief(run_ctx: _RunContext) -> str:
    """Assemble what the coder needs: latest failure line, full verdicts/outputs, history.

    Newest-first, per-section caps, hard total cap. Empty when nothing happened yet.
    """
    sections: list[str] = []
    if run_ctx.feedback:
        sections.append(f"Latest failure: {run_ctx.feedback}")
    if run_ctx.memory_digest:
        sections.append(f"Project history (recent runs in this repo):\n{run_ctx.memory_digest}")
    if run_ctx.pack:
        sections.append(f"Repository context:\n{run_ctx.pack[:3000]}")
    v = run_ctx.verdict
    if v is not None and not v.approved:
        block = f"Latest review verdict: REJECTED\n{v.comments[:1000]}"
        if v.requested_changes:
            changes = "\n- ".join(c[:200] for c in v.requested_changes[:10])
            block += f"\nRequested changes:\n- {changes}"
        sections.append(block)
    r = run_ctx.report
    if r is not None and not r.passed:
        sections.append(
            f"Latest test result: FAILED\ncommand: {r.command}\nexit: {r.exit_code}\n"
            f"error: {(r.error or '')[:500]}\noutput:\n{(r.output_tail or '')[-1000:]}"
        )
    for name in list(run_ctx.command_outputs)[-3:]:
        sections.append(f"Output of command step '{name}':\n{run_ctx.command_outputs[name][:1000]}")
    for a in reversed([x for x in run_ctx.attempts if not x.ok]):
        line = f"[{a.step}] {a.summary}"
        if a.detail:
            line += f" :: {a.detail[:300]}"
        sections.append(line[:500])
    if not sections:
        return ""
    brief = "\n\n".join(sections)
    if len(brief) > BRIEF_BUDGET:
        brief = brief[:BRIEF_BUDGET] + "\n…[brief truncated]"
    return redact(brief)


def recent_command_context(run_ctx: _RunContext, limit: int = 2, cap: int = CMD_TAIL_CAP) -> str:
    """Compact recent command outputs for non-coder agents (e.g. reviewer)."""
    names = list(run_ctx.command_outputs)[-limit:]
    if not names:
        return ""
    return redact("\n\n".join(f"[{n}]\n{run_ctx.command_outputs[n][:cap]}" for n in names))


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
    if dw.tests_passed and not run_ctx.verified:
        # `verified` (not the latest test_report) is the gate: a coder step
        # after a passing test clears it, so stale passes cannot carry a run.
        unmet.append("tests_passed")
    if dw.approved and not (result.review and result.review.approved):
        unmet.append("approved")
    if dw.committed and not (result.integration and result.integration.committed):
        unmet.append("committed")
    if unmet:
        return "definition of done not met: " + ", ".join(unmet)
    return None


def _prepare_execution(ws: Workspace, task: str, result: RunResult,
                       eff_wt: bool, eff_base: str) -> tuple[Workspace | None, str | None, RunResult | None]:
    """Create the execution workspace (isolated worktree when requested) and lock it.

    Returns (exec_ws, wt_path, early_result). When early_result is set the
    caller returns it directly (worktree creation/lock failure, already
    stamped FAILED on *result*).
    """
    exec_ws = ws
    wt_path: str | None = None
    if eff_wt:
        import tempfile
        from pathlib import Path as _P

        wt_path = str(_P(tempfile.gettempdir()) / f"devswarm-{result.run_id}")
        try:
            with _WT_CREATE_LOCK:
                tools_git.worktree_add(ws, tools_git.task_branch_name(result.run_id, task), wt_path,
                                       start_point=eff_base or "HEAD")
            exec_ws = Workspace(wt_path)
        except Exception as exc:
            result.outcome = "FAILED"
            try:
                tools_git.worktree_remove(ws, wt_path)
            except Exception:
                pass
            result.error = f"cannot create worktree: {exc}"
            _stamp(result)
            return None, wt_path, result
    try:
        _lock(exec_ws)
    except WorkspaceBusyError as exc:
        if wt_path is not None:
            try:
                tools_git.worktree_remove(ws, wt_path)
            except Exception:
                pass
        result.outcome = "FAILED"
        result.error = str(exc)
        _stamp(result)
        return None, wt_path, result
    return exec_ws, wt_path, None


def _run_on_failure_hook(exec_ws: Workspace, pipeline: PipelineConfig, config, cancel, result: RunResult) -> None:
    """Run the project [project] on_failure argv on a non-DONE run.

    Runs in run_pipeline's finally, before the workspace lock is released
    (so before the executor can advance the queue). Hook failures never
    mask the run outcome: they are recorded as events/warnings.
    """
    argv = list(pipeline.project.on_failure)
    try:
        res = tools_cmd.run_command(exec_ws, argv,
                                    timeout=float(getattr(config, "command_timeout", 120.0) or 120.0),
                                    cancel=cancel)
    except Exception as exc:
        event(result.run_id, "on_failure_failed", error=str(exc)[:300])
        result.warnings.append(f"on_failure hook failed: {exc}"[:300])
        return
    if res.cancelled:
        return  # operator cancelled the run; the hook did not execute
    tail = redact((res.stderr or res.stdout or "")[-1000:])
    if res.exit_code or res.timed_out:
        event(result.run_id, "on_failure_failed", exit_code=res.exit_code, output=tail)
        result.warnings.append(f"on_failure hook failed (exit {res.exit_code})")
    else:
        event(result.run_id, "on_failure", exit_code=0, output=tail)


def _cleanup_failure_leftovers(exec_ws: Workspace, result: RunResult) -> None:
    """Stash a failed/cancelled in-place run's leftovers (cleanup_on_failure).

    Runs inside run_pipeline's finally, BEFORE the workspace lock is
    released, so the next queued run on this workspace starts clean.
    Failures here never mask the run's original error: they are recorded
    as a `cleanup_failed` event plus a run warning instead.
    """
    label = f"dev-swarm-{result.run_id}"
    try:
        stashed = tools_git.stash_leftovers(exec_ws, label)
    except Exception as exc:
        event(result.run_id, "cleanup_failed", action="stash", stash=label,
              error=str(exc)[:300])
        result.warnings.append(f"cleanup_on_failure stash failed: {exc}"[:300])
        return
    if stashed:
        suffix = f"leftovers stashed as {label}"
        result.error = f"{result.error} | {suffix}" if result.error else suffix
        result.warnings.append(suffix)
        event(result.run_id, "cleanup", action="stash", stash=label)


def _release_execution(ws: Workspace, wt_path: str | None, exec_ws: Workspace, result: RunResult) -> None:
    """Remove the temporary worktree (if any) and release the workspace lock."""
    if wt_path is not None:
        try:
            tools_git.worktree_remove(ws, wt_path)
        except Exception as exc:
            event(result.run_id, "worktree_cleanup_failed", path=wt_path, error=str(exc)[:200])
    _unlock(exec_ws)


def run_pipeline(
    task: str, workspace_dir: str, config: RunConfig, pipeline: PipelineConfig,
    run_id: str | None = None, roles: Roles | None = None,
    cancel: threading.Event | None = None, pipeline_source: str = "",
    memory_digest: str = "",
    approval_waiter=None, store=None,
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
        eff_wt = effective_worktree(bool(getattr(config, "worktree", False)), pipeline)
        eff_base = effective_base_branch(str(getattr(config, "base_branch", "") or ""), pipeline)
    except ValueError as exc:
        result.outcome = "FAILED"
        result.error = str(exc)
        _stamp(result)
        return result
    if eff_base and not tools_git.branch_exists(ws, eff_base):
        result.outcome = "FAILED"
        result.error = f"base branch not found: {eff_base}"
        _stamp(result)
        return result
    exec_ws, wt_path, early = _prepare_execution(ws, task, result, eff_wt, eff_base)
    if early is not None:
        return early

    by_name = {s.name: i for i, s in enumerate(pipeline.steps)}
    _override_kind = getattr(config, "task_kind", "auto")
    run_ctx = _RunContext(
        memory_digest=memory_digest,
        kind=_override_kind if _override_kind != "auto" else planner.classify_task(task),
    )
    _kind_source = "override" if _override_kind != "auto" else "heuristic"
    history: list[str] = []

    def go(phase: str) -> None:
        history.append(phase)
        event(result.run_id, "phase", phase=phase, iteration=result.iterations)

    try:
        with span("run", run_id=result.run_id, task=task[:120]):
            event(result.run_id, "classified", **ClassifiedEvent(task_kind=run_ctx.kind, source=_kind_source).model_dump(exclude_none=True))
            if not getattr(config, "max_tokens", 0):
                event(result.run_id, "budget_warning",
                      **BudgetWarningEvent(reason="unlimited").model_dump(exclude_none=True))
            if eff_base and not eff_wt:
                if tools_git.status(ws):
                    return _fail(result, history,
                                 f"cannot switch to base branch {eff_base!r}: workspace has uncommitted changes", ws=exec_ws)
                try:
                    tools_git.checkout_branch(ws, eff_base)
                except Exception as exc:
                    return _fail(result, history, f"cannot switch to base branch {eff_base!r}: {exc}", ws=exec_ws)
            idx = 0
            jumps_total = 0
            step_jumps: dict[str, int] = {}
            while idx < len(pipeline.steps):
                if cancel is not None and cancel.is_set():
                    return _cancelled(result, history, ws=exec_ws)
                if config.max_tokens > 0 and run_ctx.tokens_total > config.max_tokens:
                    return _fail(result, history,
                                 f"token budget exceeded: {run_ctx.tokens_total}>{config.max_tokens}", ws=exec_ws)
                step = pipeline.steps[idx]
                if step.when and not eval_when(step.when, run_ctx.kind):
                    _attempt(run_ctx, step.name, "skip", True,
                             f"skipped: when={step.when!r} false for kind={run_ctx.kind!r}")
                    event(result.run_id, "step_skipped",
                          **StepSkippedEvent(step=step.name, when=step.when,
                                             task_kind=run_ctx.kind).model_dump(exclude_none=True))
                    idx += 1
                    continue
                if step.gate or (step.gate_if and eval_when(step.gate_if, run_ctx.kind, run_ctx.risk)):
                    event(result.run_id, "approval_requested", **ApprovalEvent(step=step.name).model_dump(exclude_none=True))
                    if approval_waiter is None:
                        msg = (f"approval gate at step {step.name!r} has no approver "
                                 "(no waiter configured for this run)")
                        _attempt(run_ctx, step.name, "gate", False, msg)
                        return _fail(result, history, msg, ws=exec_ws)
                    decision = approval_waiter(result.run_id, step)
                    if cancel is not None and cancel.is_set():
                        return _cancelled(result, history, ws=exec_ws)
                    if decision == "approve":
                        event(result.run_id, "approval_granted", **ApprovalEvent(step=step.name).model_dump(exclude_none=True))
                        _attempt(run_ctx, step.name, "gate", True, "approved by human")
                    elif decision == "auto_approve":
                        event(result.run_id, "approval_granted", **ApprovalEvent(step=step.name, auto=True).model_dump(exclude_none=True))
                        _attempt(run_ctx, step.name, "gate", True, "auto-approved (skip_approvals)")
                    elif decision == "timeout" and step.gate_on_timeout == "approve":
                        event(result.run_id, "approval_granted",
                              **ApprovalEvent(step=step.name, auto=True, timeout=True).model_dump(exclude_none=True))
                        _attempt(run_ctx, step.name, "gate", True, "auto-approved on timeout")
                    elif decision == "timeout":
                        event(result.run_id, "approval_timeout", **ApprovalEvent(step=step.name).model_dump(exclude_none=True))
                        _attempt(run_ctx, step.name, "gate", False, "approval timed out")
                        return _fail(result, history,
                                     f"approval timed out at step {step.name!r}", ws=exec_ws)
                    else:  # "reject"
                        event(result.run_id, "approval_rejected", **ApprovalEvent(step=step.name).model_dump(exclude_none=True))
                        _attempt(run_ctx, step.name, "gate", False, "rejected by human")
                        return _fail(result, history,
                                     f"approval rejected at step {step.name!r}", ws=exec_ws)
                _hist = run_ctx.histories.setdefault(step.agent_name() or step.name, [])
                if pipeline.project.history_compaction_strategy not in ("off", "native"):
                    _trim_history(_hist, max_turns=pipeline.project.history_max_turns or 20,
                                  keep_recent=pipeline.project.history_keep_recent,
                                  tool_limit=pipeline.project.history_tool_result_limit,
                                  keep_chars=pipeline.project.history_tool_result_keep)
                ctx = AgentContext(ws=exec_ws, config=config, run_id=result.run_id, task=task, cancel=cancel,
                                   step=step, mcp_servers=pipeline.mcp.servers,
                                   extra_context=recent_command_context(run_ctx),
                                   memory_digest=run_ctx.memory_digest,
                                   message_history=_hist,
                                   memory_store=store, risk=run_ctx.risk,
                                   auto_merge_below=pipeline.project.auto_merge_below,
                                   base_branch=eff_base,
                                   commit_to_base=pipeline.project.commit_to_base,
                                   coder_check=pipeline.project.coder_check,
                                   coder_write_tools=pipeline.project.coder_write_tools,
                                   context_pack=run_ctx.pack,
                                   history_max_turns=pipeline.project.history_max_turns,
                                   history_keep_recent=pipeline.project.history_keep_recent,
                                   history_tool_result_limit=pipeline.project.history_tool_result_limit,
                                   history_tool_result_keep=pipeline.project.history_tool_result_keep,
                                   history_compaction_strategy=pipeline.project.history_compaction_strategy,
                                   history_summary_refresh_turns=pipeline.project.history_summary_refresh_turns,
                                   history_summary_max_chars=pipeline.project.history_summary_max_chars,
                                   history_summary_model=pipeline.project.history_summary_model or "",
                                   reasoning_effort=pipeline.project.reasoning_effort or "")
                go(_step_phase(step, pipeline))
                from datetime import datetime, timezone
                from .agents.base import resolve_model as _resolve_model_e
                _agent_e = step.agent_name() or ""
                _role_e = ""
                _model_e = None
                if _agent_e:
                    try:
                        _def_e = pipeline.agent(_agent_e)
                        _role_e = _def_e.role
                        _model_e = step.model or _def_e.model or getattr(config, "model", None) or "heuristic"
                    except KeyError:
                        pass
                event(result.run_id, "step_started", **StepStartedEvent(
                    step=step.name,
                    step_kind=f"agent:{_role_e}" if _agent_e else step.uses,
                    phase=_step_phase(step, pipeline),
                    iteration=step_jumps.get(step.name, 0) + 1,
                    model=_model_e,
                    started_at=datetime.now(timezone.utc).isoformat(),
                    argv=list(step.argv or []) if not _agent_e else None,
                ).model_dump(exclude_none=True))
                _t0 = time.monotonic()
                _usage0 = len(getattr(ctx, "token_usage", None) or [])
                if step.uses == "fail":
                    outcome = StepOutcome(ok=False, feedback=step.message or "aborted by pipeline",
                                          fail_prefix=f"step {step.name!r} failed")
                    _attempt(run_ctx, step.name, "fail", False, outcome.feedback, step.message)
                    role = ""
                elif step.uses == "command":
                    outcome = _run_command_step(ctx, step, run_ctx)
                    role = ""
                else:
                    agent_name = step.agent_name() or ""
                    try:
                        role = pipeline.agent(agent_name).role
                    except KeyError:
                        return _fail(result, history, f"step {step.name!r} uses unknown agent {agent_name!r}", ws=exec_ws)
                    outcome = _run_agent_step(role, agent_name, ctx, run_ctx, result, roles, pipeline,
                                              step.name)
                _step_tokens = None
                _usage = getattr(ctx, "token_usage", None) or []
                if len(_usage) > _usage0:
                    _ti = sum(a for a, _b in _usage[_usage0:])
                    _to = sum(b for _a, b in _usage[_usage0:])
                    _step_tokens = (_ti, _to)
                    run_ctx.tokens_total += _ti + _to
                if getattr(ctx, "fallback_used", False) and outcome.ok:
                    outcome.ok = False
                    outcome.feedback = ("model call failed; heuristic fallback not trusted"
                                        if not outcome.feedback else outcome.feedback)
                if outcome.ok:
                    run_ctx.failure_fingerprints.pop(step.name, None)
                    run_ctx.failure_counts.pop(step.name, None)
                    run_ctx.feedback = ""
                    for w in ctx.runtime_warnings:
                        if w not in result.warnings:
                            result.warnings.append(w)
                    _emit_step_event(result.run_id, step, outcome, ctx, _t0, role, _step_tokens)
                    idx += 1
                    continue
                # cancellation cuts through retry/failure handling
                if outcome.cancelled or (cancel is not None and cancel.is_set()):
                    return _cancelled(result, history, ws=exec_ws)
                if outcome.budget_exceeded:
                    _emit_step_event(result.run_id, step, outcome, ctx, _t0, role, _step_tokens)
                    return _fail(result, history, outcome.feedback, ws=exec_ws)
                _fingerprint = re.sub(r"\d+(?:\.\d+)?s\b", "<t>",
                                      re.sub(r"\s+", " ", (outcome.feedback or "").lower())).strip()[:500]
                _prev_fp = run_ctx.failure_fingerprints.get(step.name)
                _count = (run_ctx.failure_counts.get(step.name, 0) + 1
                          if _prev_fp == _fingerprint else 1)
                run_ctx.failure_fingerprints[step.name] = _fingerprint
                run_ctx.failure_counts[step.name] = _count
                _threshold = getattr(config, "stall_gate_after", 0) or 0
                if _count >= 2 and (_threshold == 0 or _count >= _threshold):
                    if _threshold and approval_waiter is not None:
                        event(result.run_id, "approval_requested",
                              **ApprovalEvent(step=step.name, reason="stall").model_dump(exclude_none=True))
                        _decision = approval_waiter(result.run_id, step)
                        if cancel is not None and cancel.is_set():
                            return _cancelled(result, history, ws=exec_ws)
                        if _decision in ("approve", "auto_approve"):
                            run_ctx.failure_fingerprints.pop(step.name, None)
                            run_ctx.failure_counts.pop(step.name, None)
                            # fall through to normal retry routing below
                        else:
                            _emit_step_event(result.run_id, step, outcome, ctx, _t0, role, _step_tokens)
                            return _fail(result, history,
                                         f"no progress: identical failure repeated at step {step.name!r}: "
                                         f"{(outcome.feedback or '')[:200]}",
                                         ws=exec_ws)
                    else:
                        # threshold 0 (default) or no waiter to escalate to: fail fast
                        _emit_step_event(result.run_id, step, outcome, ctx, _t0, role, _step_tokens)
                        return _fail(result, history,
                                     f"no progress: identical failure repeated at step {step.name!r}: "
                                     f"{(outcome.feedback or '')[:200]}",
                                     ws=exec_ws)
                # failure: route or abort
                run_ctx.feedback = outcome.feedback
                for w in ctx.runtime_warnings:
                    if w not in result.warnings:
                        result.warnings.append(w)
                _emit_step_event(result.run_id, step, outcome, ctx, _t0, role, _step_tokens)
                budget = step.retry if step.retry is not None else config.max_iterations
                if (step.on_fail == "abort" or step_jumps.get(step.name, 0) >= budget
                        or jumps_total >= config.max_iterations):
                    return _fail(result, history, f"{outcome.fail_prefix}: {outcome.feedback}"[:500], ws=exec_ws)
                step_jumps[step.name] = step_jumps.get(step.name, 0) + 1
                jumps_total += 1
                result.iterations = jumps_total
                target = step.retry_from or step.name
                if target not in by_name:
                    return _fail(result, history, f"step {step.name!r} retries from unknown step {target!r}", ws=exec_ws)
                event(result.run_id, "retry", **RetryEvent(step=step.name, target=target, feedback=outcome.feedback[:200]).model_dump(exclude_none=True))
                idx = by_name[target]
            if (unmet := _check_done(result, pipeline, run_ctx)) is not None:
                return _fail(result, history, unmet, ws=exec_ws)
            _stamp(result)
            result.outcome = "DONE"
            result.phase = Phase.DONE
            result.phase_history = [*history, Phase.DONE.value]
            event(result.run_id, "done",
                  branch=result.integration.branch if result.integration else "",
                  commit=result.integration.commit if result.integration else "")
            return result
    finally:
        if wt_path is None and pipeline.project.cleanup_on_failure and result.outcome != "DONE":
            _cleanup_failure_leftovers(exec_ws, result)
        if pipeline.project.on_failure and result.outcome != "DONE":
            _run_on_failure_hook(exec_ws, pipeline, config, cancel, result)
        _release_execution(ws, wt_path, exec_ws, result)


def run_orchestration(
    task: str, workspace_dir: str, config: RunConfig, run_id: str | None = None,
    roles: Roles | None = None, pipeline: PipelineConfig | None = None,
    cancel: threading.Event | None = None, pipeline_source: str = "",
    memory_digest: str = "", approval_waiter=None, store=None,
) -> RunResult:
    if pipeline is None:
        pipeline, resolved = resolve_pipeline(None, workspace_dir)
        pipeline_source = pipeline_source or resolved
    return run_pipeline(task, workspace_dir, config, pipeline, run_id=run_id, roles=roles,
                        cancel=cancel, pipeline_source=pipeline_source, memory_digest=memory_digest,
                        approval_waiter=approval_waiter, store=store)


def _cancelled(result: RunResult, history: list[str], ws: Workspace | None = None) -> RunResult:
    _stamp(result)
    result.outcome = "CANCELLED"
    result.phase = Phase.CANCELLED
    result.phase_history = [*history, Phase.CANCELLED.value]
    note = "cancelled by operator"
    try:
        ws = ws or Workspace(result.workspace_dir)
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


def _fail(result: RunResult, history: list[str], error: str, ws: Workspace | None = None) -> RunResult:
    _stamp(result)
    result.outcome = "FAILED"
    result.phase = Phase.FAILED
    result.phase_history = [*history, Phase.FAILED.value]
    result.error = error
    try:
        current = tools_git.status(ws or Workspace(result.workspace_dir))
        if current:
            result.error += f" | git status: {current[:200]}"
    except Exception:
        pass
    event(result.run_id, "failed", error=error[:300])
    return result
