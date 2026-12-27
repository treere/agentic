"""Minimal .env loader (stdlib only). Never overrides real environment variables.

Two modes:
- `load_dotenv_file`/`ensure_env`: process-global setdefault (CLI single-run use).
- `snapshot_env` + `scoped_env`: per-run snapshot applied via contextvar and
  restored afterwards, so one long-lived service process never leaks one
  workspace's secrets into another workspace's runs. Real env wins per-key.
"""

from __future__ import annotations

import contextvars
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_SCOPED: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar(
    "dev_swarm_scoped_env", default=None
)

# Keys that entered os.environ only from the current directory's .env at
# startup (service mode). A workspace .env may override these in a run
# snapshot; keys from the real environment or an explicit --env-file may not.
_STARTUP_FILE_KEYS: set[str] = set()


def parse_env_file(path: str | Path) -> dict[str, str]:
    """Parse KEY=VALUE lines (comments/quotes/export tolerated). Never raises on bad lines."""
    p = Path(path).expanduser()
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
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
        out[key] = value
    return out


def load_dotenv_file(path: str | Path) -> bool:
    """Load KEY=VALUE lines into os.environ (setdefault semantics). Returns True if read."""
    vals = parse_env_file(path)
    for k, v in vals.items():
        os.environ.setdefault(k, v)
    return Path(path).expanduser().is_file()


def _candidates(explicit: str | None, workspace: str | None) -> list[str]:
    out: list[str] = []
    if explicit:
        out.append(explicit)
    if workspace:
        out.append(str(Path(workspace).expanduser() / ".env"))
    out.append(str(Path.cwd() / ".env"))
    return out


def ensure_env(explicit: str | None = None, workspace: str | None = None) -> list[str]:
    """Load env files: explicit --env-file wins, then <workspace>/.env, then ./.env.

    Real environment variables always win (never overridden). Returns loaded paths.
    """
    loaded = []
    cwd_cand = str(Path.cwd() / ".env")
    for cand in _candidates(explicit, workspace):
        before = set(os.environ)
        try:
            if load_dotenv_file(cand):
                loaded.append(cand)
                if cand == cwd_cand:
                    _STARTUP_FILE_KEYS.update(set(os.environ) - before)
        except OSError:
            continue
    return loaded


def snapshot_env(explicit: str | None = None, workspace: str | None = None) -> dict[str, str]:
    """Merged file values (explicit > workspace > cwd), minus keys present in the real env.

    The returned dict is safe to apply per-run: it never overrides real env.
    """
    merged: dict[str, str] = {}
    for cand in reversed(_candidates(explicit, workspace)):  # lowest precedence first
        try:
            merged.update(parse_env_file(cand))
        except OSError:
            continue
    return {k: v for k, v in merged.items()
            if k not in os.environ or k in _STARTUP_FILE_KEYS}


@contextmanager
def scoped_env(mapping: dict[str, str] | None) -> Iterator[None]:
    """Apply a run-scoped env snapshot for the block; restore afterwards. Never mutates os.environ."""
    token = _SCOPED.set(dict(mapping or {}))
    try:
        yield
    finally:
        _SCOPED.reset(token)


def scoped_snapshot() -> dict[str, str]:
    """Copy of the currently scoped run env ({} outside a scoped block)."""
    return dict(_SCOPED.get() or {})


def env_get(name: str, default: str | None = None) -> str | None:
    """Scoped run env first, then process env (real env wins over files by construction)."""
    scoped = _SCOPED.get()
    if scoped is not None and name in scoped:
        return scoped[name]
    return os.environ.get(name, default)
