"""Scoped command runner: cwd forced to workspace, timeout + bounded output."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time

from pydantic import BaseModel

from .dotenv import scoped_snapshot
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
                start_new_session=True,
                env={**os.environ, **scoped_snapshot()},
            )
        except OSError as exc:
            return CommandResult(exit_code=127, stdout="", stderr=str(exc)[:2000])

        def _kill_group() -> None:
            # Kill the whole group: grandchildren left behind would keep the
            # stdout/stderr pipes open and block the final drain for as long
            # as they live, defeating the timeout entirely.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.kill()
                except Exception:
                    pass

        deadline = time.monotonic() + timeout
        out = err = ""
        while True:
            if cancel is not None and cancel.is_set():
                _kill_group()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                return CommandResult(exit_code=-1, stdout="", stderr="", cancelled=True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _kill_group()
                try:
                    out, err = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    out, err = "", ""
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
