"""Aggregate statistics over recorded runs (shared by CLI `stats` and MCP)."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from typing import Any

from datetime import datetime, timedelta, timezone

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


def _payload(ev: dict[str, Any]) -> dict[str, Any]:
    try:
        return json.loads(ev["payload"]) if isinstance(ev["payload"], str) else (ev["payload"] or {})
    except Exception:
        return {}


def compute_stats(store: RunStore, workspace_like: str | None = None,
                  since: str | None = None, until: str | None = None) -> dict[str, Any]:
    rows = store.list_runs_filtered(workspace_like=workspace_like, since=since, until=until, limit=100000)
    by_outcome: Counter[str] = Counter(r["outcome"] for r in rows)
    term = [r for r in rows if r["outcome"] != "RUNNING"]
    done = by_outcome.get("DONE", 0)
    durs: list[float] = []
    for r in term:
        try:
            a, b = r.get("created_at"), r.get("finished_at")
            if a and b:
                durs.append((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds())
        except Exception:
            pass
    fails: Counter[str] = Counter()
    tok_in = tok_out = 0
    tok_by_model: Counter[str] = Counter()
    tok_by_ws: Counter[str] = Counter()
    for r in rows:
        for ev in store.all_events(r["run_id"]):
            p = _payload(ev)
            if ev["kind"] == "step" and not p.get("ok", True):
                fails[p.get("step", "?")] += 1
            if ev["kind"] == "step" and p.get("tokens_in") is not None:
                ti, to = int(p["tokens_in"]), int(p.get("tokens_out") or 0)
                tok_in += ti
                tok_out += to
                tok_by_model[p.get("model") or "unknown"] += ti + to
                tok_by_ws[r["workspace_dir"]] += ti + to
    by_ws: Counter[str] = Counter(r["workspace_dir"] for r in rows)
    return {
        "runs": len(rows),
        "terminal": len(term),
        "by_outcome": dict(sorted(by_outcome.items())),
        "success_rate": (done / len(term)) if term else None,
        "avg_iterations": (sum(r["iterations"] for r in term) / len(term)) if term else None,
        "avg_duration_s": (sum(durs) / len(durs)) if durs else None,
        "durations_n": len(durs),
        "top_failing_steps": [{"step": s, "count": n} for s, n in fails.most_common(5)],
        "tokens": {
            "in": tok_in, "out": tok_out,
            "by_model": [{"model": m, "tokens": n} for m, n in tok_by_model.most_common(5)],
            "by_workspace": [{"workspace": w, "tokens": n} for w, n in tok_by_ws.most_common(10)],
        },
        "by_workspace": [{"workspace": w, "runs": n} for w, n in by_ws.most_common(10)],
    }
