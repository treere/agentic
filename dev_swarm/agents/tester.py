"""Tester: runs the verification declared on its pipeline step -> TestReport."""

from __future__ import annotations

from .. import tools_cmd
from ..models import TestReport
from ..observability import span
from .base import AgentContext


def run_tests(ctx: AgentContext) -> TestReport:
    with span("agent.tester", run_id=ctx.run_id):
        step = getattr(ctx, "step", None)
        argv = list(step.argv) if step is not None and step.argv else []
        if not argv:
            name = step.name if step is not None else "test"
            return TestReport(
                passed=False, incomplete=True,
                error=f"tester step {name!r} declares no `argv` — "
                      "verification lives in the pipeline TOML, add e.g. "
                      'argv = ["pytest", "-q"] to the step',
            )
        res = tools_cmd.run_command(ctx.ws, argv, timeout=ctx.config.command_timeout,
                                    cancel=getattr(ctx, "cancel", None))
        if res.cancelled:
            return TestReport(passed=False, error="cancelled by operator")
        if res.timed_out:
            return TestReport(
                passed=False, command=" ".join(argv), exit_code=124,
                output_tail=res.stdout[-4000:], error="command timed out",
            )
        if res.exit_code != 0:
            return TestReport(
                passed=False, command=" ".join(argv), exit_code=res.exit_code,
                output_tail=res.stdout[-4000:],
                error=(res.stderr or res.stdout)[-2000:],
            )
        return TestReport(passed=True, command=" ".join(argv),
                           exit_code=0, output_tail=res.stdout[-4000:])
