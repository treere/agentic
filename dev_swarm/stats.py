"""Aggregate statistics over recorded runs (shared by CLI `stats` and MCP)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from .store import RunStore


def parse_time(value: str) -> str:
    """Accept ISO timestamps or `<N>d|h|m` ago shorthands; return ISO string."""
    import re

    m = re.fullmatch(r"(\d+)([dhm])", value.strip())
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {"d": timedelta(days=n), "h": timedelta(hours=n), "m": timedelta(minutes=n)}[unit]
        return (datetime.now(timezone.utc) - delta).isoformat()
    try:
        return datetime.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f"bad time {value!r} (expected ISO or e.g. '7d')")


def compute_stats(store: RunStore, workspace_like: str | None = None,
                  since: str | None = None, until: str | None = None) -> dict[str, Any]:
    rows = store.list_runs_filtered(workspace_like=workspace_like, since=since,
                                    until=until, limit=100000, light=True)
    by_outcome: Counter[str] = Counter(r["outcome"] for r in rows)
    term = [r for r in rows if r["outcome"] not in ("RUNNING", "QUEUED")]
    done = by_outcome.get("DONE", 0)
    durs: list[float] = []
    queue_waits: list[float] = []
    for r in rows:
        try:
            created = datetime.fromisoformat(r["created_at"]) if r.get("created_at") else None
            started = datetime.fromisoformat(r["started_at"]) if r.get("started_at") else created
            finished = datetime.fromisoformat(r["finished_at"]) if r.get("finished_at") else None
            # Guard against incoherent legacy/fixture timestamps: a start
            # outside [created, finished] cannot be a real execution start.
            if started is not None and created is not None and started < created:
                started = created
            if started is not None and finished is not None and started > finished:
                started = created
            if r["outcome"] not in ("RUNNING", "QUEUED") and finished and started:
                durs.append((finished - started).total_seconds())
            if created and r.get("started_at") and started and started >= created:
                queue_waits.append((started - created).total_seconds())
        except Exception:
            pass
    fails: Counter[str] = Counter()
    tok_in = tok_out = 0
    tok_by_model: Counter[str] = Counter()
    tok_by_ws: Counter[str] = Counter()
    for ws_dir, step, ok, model, count, tin, tout in store.step_signal_totals(
            workspace_like=workspace_like, since=since, until=until):
        if ok is not None and not ok:
            fails[step or "?"] += int(count)
        if tin is not None:
            ti, to = int(tin), int(tout or 0)
            tok_in += ti
            tok_out += to
            tok_by_model[model or "unknown"] += ti + to
            tok_by_ws[ws_dir] += ti + to
    by_ws: Counter[str] = Counter(r["workspace_dir"] for r in rows)
    return {
        "runs": len(rows),
        "terminal": len(term),
        "by_outcome": dict(sorted(by_outcome.items())),
        "success_rate": (done / len(term)) if term else None,
        "avg_iterations": (sum(r["iterations"] for r in term) / len(term)) if term else None,
        "avg_duration_s": (sum(durs) / len(durs)) if durs else None,
        "avg_queue_wait_s": (sum(queue_waits) / len(queue_waits)) if queue_waits else None,
        "queue_waits_n": len(queue_waits),
        "durations_n": len(durs),
        "top_failing_steps": [{"step": s, "count": n} for s, n in fails.most_common(5)],
        "tokens": {
            "in": tok_in, "out": tok_out,
            "by_model": [{"model": m, "tokens": n} for m, n in tok_by_model.most_common(5)],
            "by_workspace": [{"workspace": w, "tokens": n} for w, n in tok_by_ws.most_common(10)],
        },
        "by_workspace": [{"workspace": w, "runs": n} for w, n in by_ws.most_common(10)],
    }
