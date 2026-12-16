"""Tester: runs configured verification commands -> typed TestReport."""

from __future__ import annotations

from .. import tools_cmd
from ..models import TestReport
from ..observability import span
from .base import AgentContext


def run_tests(ctx: AgentContext) -> TestReport:
    with span("agent.tester", run_id=ctx.run_id):
        if not ctx.config.verify_commands:
            return TestReport(passed=False, incomplete=True, error="no verification commands configured")
        tails: list[str] = []
        for argv in ctx.config.verify_commands:
            res = tools_cmd.run_command(ctx.ws, argv, timeout=ctx.config.command_timeout)
            tails.append(f"$ {' '.join(argv)}\nexit={res.exit_code}\n{res.stdout[-2000:]}")
            if res.timed_out:
                return TestReport(
                    passed=False, command=" ".join(argv), exit_code=124,
                    output_tail="\n".join(tails)[-4000:], error="command timed out",
                )
            if res.exit_code != 0:
                return TestReport(
                    passed=False, command=" ".join(argv), exit_code=res.exit_code,
                    output_tail="\n".join(tails)[-4000:],
                    error=(res.stderr or res.stdout)[-2000:],
                )
        return TestReport(passed=True, command="; ".join(" ".join(c) for c in ctx.config.verify_commands),
                           exit_code=0, output_tail="\n".join(tails)[-4000:])
