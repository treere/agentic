"""Secret-safe helpers + Logfire/OTel-compatible spans and run events."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

log = logging.getLogger("dev_swarm")

_SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?([^\s'\"]+)"),
    re.compile(r"\b(sk-[A-Za-z0-9-_]{8,}|ghp_[A-Za-z0-9]{8,}|xox[bap]-[A-Za-z0-9-]{8,})"),
]

_configured_secrets: list[str] = []
_event_sinks: list[object] = []


def add_event_sink(fn: object) -> None:
    """Register a callable(run_id, kind, payload_dict). Never breaks the run."""
    if fn not in _event_sinks:
        _event_sinks.append(fn)


def has_event_sinks() -> bool:
    return bool(_event_sinks)


def add_secret(value: str) -> None:
    if value and len(value) >= 8 and value not in _configured_secrets:
        _configured_secrets.append(value)
        # Secrets register per workspace .env over a service's life; keep the
        # exact-value redaction list (scanned on every redact call) bounded.
        del _configured_secrets[:-1000]


_store_target: object | None = None
_store_sink_registered = False


def attach_event_store(store: object) -> None:
    """Persist run events into *store* (one sink; latest store wins).

    Shared by the HTTP service and the MCP server so both transports use the
    same sink instead of their own globals. The store must provide
    ``append_event(run_id, kind, payload)``.
    """
    global _store_target, _store_sink_registered
    _store_target = store
    if not _store_sink_registered:
        def _sink(run_id: str, kind: str, payload: dict) -> None:
            if _store_target is not None:
                _store_target.append_event(run_id, kind, payload)  # type: ignore[attr-defined]

        add_event_sink(_sink)
        _store_sink_registered = True


def redact(text):
    """Redact secret-looking values. Never raises; passes non-strings through."""
    if not isinstance(text, str):
        return text
    try:
        out = text or ""
        for pat in _SECRET_PATTERNS:
            out = pat.sub(lambda m: m.group(0).replace(m.group(2) if m.lastindex else m.group(0), "***REDACTED***") if m.lastindex else "***REDACTED***", out)
        for secret in _configured_secrets:
            if secret and secret in out:
                out = out.replace(secret, "***REDACTED***")
        return out
    except Exception:  # shortcut: redaction must never break a run, widen if noisy
        return "***REDACTED***"


def _logfire():
    try:
        import logfire  # type: ignore

        if os.getenv("LOGFIRE_TOKEN") and not getattr(_logfire, "_configured", False):
            logfire.configure()
            _logfire._configured = True  # type: ignore[attr-defined]
        return logfire
    except Exception:
        return None


@contextmanager
def span(span_name: str, **attrs: object) -> Iterator[None]:
    """Run/agent/tool span. Uses Logfire when available, else stdlib logging."""
    safe = {k: (redact(v) if isinstance(v, str) else v) for k, v in attrs.items()}
    lf = _logfire()
    if lf is not None:
        entered = False
        try:
            with lf.span(span_name, **safe):
                entered = True
                yield
            return
        except Exception:
            if entered:
                raise  # body exception: propagate untouched, never yield twice
            pass  # setup failed before entering: fall through to logging span
    started = datetime.now(timezone.utc)
    log.info("span start: %s %s", span_name, safe)
    try:
        yield
        log.info("span ok: %s (%.2fs)", span_name, (datetime.now(timezone.utc) - started).total_seconds())
    except Exception as exc:
        log.warning("span error: %s: %s", span_name, redact(str(exc)))
        raise


def event(run_id: str, kind: str, **fields: object) -> None:
    """Structured run event (state transitions, verdicts, outcome)."""
    safe = {k: (redact(v) if isinstance(v, str) else v) for k, v in fields.items()}
    lf = _logfire()
    payload = {"run_id": run_id, "kind": kind, **safe}
    for sink in list(_event_sinks):
        try:
            sink(run_id, kind, dict(payload))  # type: ignore[operator]
        except Exception:
            pass
    if lf is not None:
        try:
            lf.info("run_event", **payload)
            return
        except Exception:
            pass
    log.info("run_event %s", payload)
