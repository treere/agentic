"""Minimal .env loader (stdlib only). Never overrides real environment variables."""

from __future__ import annotations

import os
from pathlib import Path


def load_dotenv_file(path: str | Path) -> bool:
    """Load KEY=VALUE lines into os.environ (setdefault semantics). Returns True if read."""
    p = Path(path).expanduser()
    if not p.is_file():
        return False
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not key or not (key[0].isalpha() or key[0] == "_") or not key.replace("_", "").isalnum():
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)
    return True


def ensure_env(explicit: str | None = None, workspace: str | None = None) -> list[str]:
    """Load env files: explicit --env-file wins, then <workspace>/.env, then ./.env.

    Real environment variables always win (never overridden). Returns loaded paths.
    """
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    if workspace:
        candidates.append(str(Path(workspace).expanduser() / ".env"))
    candidates.append(str(Path.cwd() / ".env"))
    loaded = []
    for cand in candidates:
        try:
            if load_dotenv_file(cand):
                loaded.append(cand)
        except OSError:
            continue
    return loaded
