"""Scoped command runner: cwd forced to workspace, timeout + bounded output."""

from __future__ import annotations

import subprocess

from pydantic import BaseModel

from .observability import span
from .workspace import Workspace

OUTPUT_LIMIT = 8000


class CommandResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False


def run_command(
    ws: Workspace, argv: list[str], timeout: float = 120.0
) -> CommandResult:
    with span("tool.run_command", argv=" ".join(argv), timeout=timeout):
        try:
            proc = subprocess.run(
                argv,
                cwd=str(ws.root),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return CommandResult(
                exit_code=proc.returncode,
                stdout=(proc.stdout or "")[-OUTPUT_LIMIT:],
                stderr=(proc.stderr or "")[-OUTPUT_LIMIT:],
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return CommandResult(exit_code=124, stdout=out[-OUTPUT_LIMIT:], stderr=err[-OUTPUT_LIMIT:], timed_out=True)
