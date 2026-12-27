"""Native tools for planner/coder/reviewer agents (pydantic-ai FunctionToolset).

Attached when a model is configured and the agent's tools include `read`.
By default coder writes stay structured output (`files`/`edits`) applied
atomically by the harness, preserving the minimal-diff and
validate-before-write guarantees. Only with `[project] coder_write_tools`
does the built-in coder also get the native `write_file` tool (bounded,
confined like harness writes). Deps = the Workspace.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic_ai import FunctionToolset, ModelRetry, RunContext

from . import tools_cmd, tools_fs
from .observability import redact
from .workspace import Workspace

_READ_CAP = 20_000
_GREP_MAX_LINES = 100
_GREP_MAX_FILE_BYTES = 200_000
_SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__"}


def read_file(ctx: RunContext[Workspace], path: str) -> str:
    """Read a text file in the workspace (bounded to 20000 chars)."""
    try:
        target = ctx.deps.resolve(path)
        with target.open("r", encoding="utf-8", errors="replace") as fh:
            return redact(fh.read(_READ_CAP + 1)[:_READ_CAP])
    except OSError as exc:
        raise ModelRetry(f"cannot read {path!r}: {exc.strerror or exc}") from exc
    except Exception as exc:  # path escapes etc: let the model correct itself
        raise ModelRetry(str(exc)) from exc


def list_files(ctx: RunContext[Workspace], pattern: str = "**/*") -> list[str]:
    """List workspace files matching a glob pattern (bounded, heavy dirs pruned)."""
    return tools_fs.list_files(ctx.deps, pattern)


def grep(ctx: RunContext[Workspace], pattern: str, path: str = "") -> str:
    """Search workspace text files for a regex pattern (bounded matches).

    Skips .git and heavy dirs and files over 200KB. Returns up to 100
    `path:line: text` hits. `path` optionally narrows to a file or folder.
    """
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise ModelRetry(f"invalid regex {pattern!r}: {exc}") from exc
    root = ctx.deps.root
    base = ctx.deps.resolve(path) if path else root
    candidates: list[Path] = []
    if base.is_file():
        candidates = [base]
    else:
        for p in sorted(base.rglob("*")):
            if any(part in _SKIP_DIRS for part in p.relative_to(root).parts[:-1]):
                continue
            if p.is_file():
                candidates.append(p)
    hits: list[str] = []
    for p in candidates:
        try:
            if p.stat().st_size > _GREP_MAX_FILE_BYTES:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = str(p.relative_to(root))
        for lineno, line in enumerate(text.splitlines(), start=1):
            if rx.search(line):
                hits.append(f"{rel}:{lineno}: {line.strip()[:200]}")
                if len(hits) >= _GREP_MAX_LINES:
                    return redact("\n".join(hits))
    return redact("\n".join(hits)) if hits else "(no matches)"


def make_remember_tool(writer):
    """Build the `remember` tool persisting via *writer(content, tags) -> entry id*."""

    def remember(ctx: RunContext[Workspace], content: str, tags: str = "") -> str:
        """Record a durable project-memory entry (decision, convention, gotcha) for future runs in this repo."""
        text = (content or "").strip()
        if not text:
            raise ModelRetry("content must not be empty")
        entry_id = writer(text[:500], [t.strip() for t in tags.split(",") if t.strip()])
        return f"remembered (entry {entry_id})"

    return remember


def write_file(ctx: RunContext[Workspace], path: str, content: str) -> str:
    """Write a text file in the workspace (bounded 100000 chars; .git and escapes rejected)."""
    if len(content) > 100_000:
        raise ModelRetry(f"content too large ({len(content)} chars, max 100000); split the write")
    try:
        target = tools_fs.validate_write_path(ctx.deps, path)
    except Exception as exc:
        raise ModelRetry(str(exc)) from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    return f"wrote {path} ({len(content)} chars)"


def make_run_check_tool(check_argv: list[str], timeout: float, cancel_event=None):
    """Build the `run_check` tool: run the project check argv, return bounded tail."""
    argv = list(check_argv)

    def run_check(ctx: RunContext[Workspace]) -> str:
        """Run the project-configured check command (e.g. typecheck) and return its bounded output tail."""
        res = tools_cmd.run_command(ctx.deps, argv, timeout=timeout, cancel=cancel_event)
        tail = redact(((res.stderr or res.stdout) if res.exit_code or res.timed_out
                       else (res.stdout or ""))[-4000:])
        status = "timeout" if res.timed_out else ("cancelled" if res.cancelled else f"exit {res.exit_code}")
        return f"[{status}] {tail}"

    return run_check


def build_read_toolset(writer=None, include_read: bool = True,
                       check_argv: list[str] | None = None,
                       check_timeout: float = 120.0, cancel_event=None,
                       write_tools: bool = False) -> FunctionToolset[Workspace]:
    """Fresh toolset bound to deps=Workspace at call time.

    Read tools are included when *include_read*; the `remember` write-back
    tool is included when a memory *writer* callable is supplied; the
    `run_check` tool is included when *check_argv* is non-empty.
    """
    tools: list = [read_file, list_files, grep] if include_read else []
    if writer is not None:
        tools.append(make_remember_tool(writer))
    if check_argv:
        tools.append(make_run_check_tool(check_argv, check_timeout, cancel_event))
    if write_tools:
        tools.append(write_file)
    return FunctionToolset(tools)
