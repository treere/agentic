"""Filesystem tools bound to a Workspace."""

from __future__ import annotations

from pathlib import Path

from .observability import redact, span
from .workspace import Workspace


def read_file(ws: Workspace, rel: str) -> str:
    with span("tool.read_file", path=rel):
        return ws.resolve(rel).read_text()


def validate_write_path(ws: Workspace, rel: str) -> Path:
    """Resolve *rel* for writing; reject escapes and anything inside `.git`.

    The `.git` check runs on the RESOLVED path, so a symlink inside the
    workspace pointing into `.git` cannot smuggle the write past it.
    """
    target = ws.resolve(rel)
    if ".git" in target.relative_to(ws.root).parts:
        raise ValueError(f"refusing to write inside .git: {rel!r}")
    return target


def write_file(ws: Workspace, rel: str, content: str) -> str:
    with span("tool.write_file", path=rel, bytes=len(content)):
        target = validate_write_path(ws, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return str(target.relative_to(ws.root))


_SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__"}


def list_files(ws: Workspace, pattern: str = "**/*") -> list[str]:
    import os

    with span("tool.list_files", pattern=redact(pattern)):
        root = ws.root
        out: list[str] = []
        if pattern == "**/*":
            # Pruned walk: never descend into skipped trees, stop at the cap
            # without materializing every path in the repo.
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
                for name in sorted(filenames):
                    out.append(str(Path(dirpath, name).relative_to(root)).replace(os.sep, "/"))
                    if len(out) >= 500:
                        return out
            return out
        for p in root.glob(pattern):
            if any(part in _SKIP_DIRS for part in p.relative_to(root).parts[:-1]):
                continue
            if p.is_file():
                out.append(str(p.relative_to(root)))
            if len(out) >= 500:
                break
        return out
