"""Scoped command runner: cwd forced to workspace, timeout + bounded output."""

from __future__ import annotations

import subprocess
import threading
import time

from pydantic import BaseModel

from .observability import span
from .workspace import Workspace

OUTPUT_LIMIT = 8000


class CommandResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False


def run_command(
    ws: Workspace, argv: list[str], timeout: float = 120.0,
    cancel: threading.Event | None = None,
) -> CommandResult:
    with span("tool.run_command", argv=" ".join(argv), timeout=timeout):
        if cancel is not None and cancel.is_set():
            return CommandResult(exit_code=-1, stdout="", stderr="", cancelled=True)
        try:
            proc = subprocess.Popen(
                argv, cwd=str(ws.root),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
        except OSError as exc:
            return CommandResult(exit_code=127, stdout="", stderr=str(exc)[:2000])
        deadline = time.monotonic() + timeout
        out = err = ""
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                return CommandResult(exit_code=-1, stdout="", stderr="", cancelled=True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                out, err = proc.communicate()
                return CommandResult(exit_code=124, stdout=(out or "")[-OUTPUT_LIMIT:],
                                     stderr=(err or "")[-OUTPUT_LIMIT:], timed_out=True)
            try:
                # communicate() drains the pipes while waiting: a command
                # printing more than the pipe buffer cannot deadlock us.
                # Retrying after TimeoutExpired does not lose output.
                out, err = proc.communicate(timeout=min(0.2, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        return CommandResult(exit_code=proc.returncode,
                             stdout=(out or "")[-OUTPUT_LIMIT:], stderr=(err or "")[-OUTPUT_LIMIT:])
