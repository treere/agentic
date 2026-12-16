"""Filesystem tools bound to a Workspace."""

from __future__ import annotations

from pathlib import Path

from .observability import redact, span
from .workspace import Workspace


def read_file(ws: Workspace, rel: str) -> str:
    with span("tool.read_file", path=rel):
        return ws.resolve(rel).read_text()


def write_file(ws: Workspace, rel: str, content: str) -> str:
    with span("tool.write_file", path=rel, bytes=len(content)):
        target = ws.resolve(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return str(target.relative_to(ws.root))


def list_files(ws: Workspace, pattern: str = "**/*") -> list[str]:
    from pathlib import Path as _P

    with span("tool.list_files", pattern=redact(pattern)):
        root = ws.root
        out: list[str] = []
        for p in sorted(root.glob(pattern)):
            if p.is_file() and not str(p).startswith(str(root / ".git")):
                try:
                    out.append(str(_P(p).relative_to(root)))
                except ValueError:
                    continue
            if len(out) >= 500:
                break
        return out
