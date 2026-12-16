"""Workspace root binding: every path resolves inside the target dir."""

from __future__ import annotations

from pathlib import Path


class PathEscapeError(ValueError):
    pass


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"workspace does not exist: {self.root}")

    def resolve(self, rel: str | Path) -> Path:
        """Resolve *rel* inside the workspace; reject escapes (incl. symlinks)."""
        candidate = (self.root / Path(rel)).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError:
            raise PathEscapeError(f"path escapes workspace: {rel!r}")
        return candidate

    def is_git_repo(self) -> bool:
        return (self.root / ".git").exists()
