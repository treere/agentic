"""Read-mostly run-history commands: history, export, stats, prune, cleanup-branches.

Split out of cli.py so the CLI core (parser + dispatch + HTTP client)
stays focused; these handlers operate on the SQLite store directly.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .projects import collect_branch_diff

def _store_for(db: str) -> "RunStore":
    from .store import RunStore

    return RunStore(db)


def _parse_time(value: str) -> str:
    from .stats import parse_time

    return parse_time(value)


def _present_run_row(row: dict) -> dict:
    from .projects import present_run

    return present_run(dict(row))







# ---- run history (read-mostly analysis over the store) --------------------

def _short(iso: str | None) -> str:
    return (iso or "")[:16].replace("T", " ")


def _cmd_history(args) -> int:
    try:
        since = _parse_time(args.since) if args.since else None
        until = _parse_time(args.until) if args.until else None
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    store = _store_for(args.db)
    if args.run_id:
        import json as _json

        row = store.get_run(args.run_id)
        if row is None:
            print(f"unknown run id: {args.run_id}", file=sys.stderr)
            return 1
        rec = _present_run_row(row)
        print(f"run {rec['run_id']}: {rec['outcome']} (phase={rec['phase']}, iters={rec['iterations']})")
        print(f"task: {rec['task']}")
        print(f"workspace: {rec['workspace_dir']}  pipeline: {rec.get('pipeline_source') or 'default'}")
        print(f"created: {_short(rec['created_at'])}  finished: {_short(rec.get('finished_at')) or '—'}")
        if rec.get('started_at'):
            print(f"started: {_short(rec['started_at'])}")
        _integ = rec.get("integration") or {}
        if _integ.get("branch"):
            print(f"branch: {_integ['branch']} commit: {(_integ.get('commit') or '')[:12]}")
        print("timeline:")
        for ev in store.all_events(args.run_id):
            try:
                payload = _json.loads(ev["payload"]) if isinstance(ev["payload"], str) else ev["payload"]
            except Exception:
                payload = {}
            detail = payload.get("phase") or payload.get("step") or payload.get("error", "")[:80]
            model = payload.get("model")
            dur = payload.get("duration_ms")
            tok = (f" {payload['tokens_in']}/{payload['tokens_out']}tok"
                   if payload.get("tokens_in") is not None else "")
            extra = "".join([
                f" model={model}" if model else "",
                f" {dur}ms" if dur is not None else "",
                tok,
            ])
            print(f"  {ev['ts'][:19]:19} {ev['kind']:8} {detail}{extra}")
        return 0
    rows = store.list_runs_filtered(outcome=args.outcome, workspace_like=args.workspace,
                                    task_like=args.task, since=since, until=until, limit=args.limit)
    print(f"{'run':12} {'outcome':11} {'iters':5} {'age':16} task")
    for r in rows:
        task = (r["task"] or "")[:60].replace("\n", " ")
        print(f"{r['run_id']:12} {r['outcome']:11} {r['iterations']:<5} {_short(r['created_at']):16} {task}")
    print(f"({len(rows)} runs)")
    return 0


def _collect_diff(row: dict) -> dict:
    """Best-effort branch diff for export; unavailable when the workspace is gone."""
    try:
        d = collect_branch_diff(row)
        d["diff"] = d["diff"][:20000]
        return d
    except Exception as exc:
        return {"unavailable": str(exc)[:200]}


def _export_markdown(rec: dict, events: list[dict], diff: dict) -> str:
    import json as _json

    def pay(ev):
        try:
            return _json.loads(ev["payload"]) if isinstance(ev["payload"], str) else ev["payload"]
        except Exception:
            return {}

    lines = [f"# Run {rec['run_id']} — {rec['outcome']}", "",
             f"- task: {rec['task']}", f"- workspace: {rec['workspace_dir']}",
             f"- pipeline: {rec.get('pipeline_source') or 'default'}",
             f"- created: {rec.get('created_at')}  finished: {rec.get('finished_at') or '—'}",
             f"- iterations: {rec.get('iterations', 0)}  phase: {rec.get('phase')}", ""]
    integ = rec.get("integration") or {}
    if integ.get("branch"):
        lines += [f"- branch: {integ['branch']} @ {(integ.get('commit') or '')[:12]} pushed={integ.get('pushed')}", ""]
    lines += ["## Timeline", "", "| time | kind | detail |", "|---|---|---|"]
    for ev in events:
        p = pay(ev)
        detail = (p.get("phase") or p.get("step") or p.get("error", ""))[:120]
        model = f" model={p['model']}" if p.get("model") else ""
        dur = f" {p['duration_ms']}ms" if p.get("duration_ms") is not None else ""
        lines.append(f"| {ev['ts'][:19]} | {ev['kind']} | {detail}{model}{dur} |")
    lines += ["", "## Verdicts", ""]
    for key in ("plan", "test_report", "review"):
        v = rec.get(key)
        lines.append(f"### {key}")
        lines.append("```json" if v else "_none_")
        if v:
            lines.append(_json.dumps(v, indent=2)[:3000])
            lines.append("```")
        lines.append("")
    if rec.get("error"):
        lines += ["## Error", "", str(rec["error"])[:1000], ""]
    lines += ["## Diff", ""]
    if "files" in diff:
        lines.append(f"{len(diff['files'])} files vs `{diff.get('base', '')[:12]}`"
                     + (" (TRUNCATED)" if diff.get("truncated") else ""))
        for f in diff["files"]:
            lines.append(f"- {f['path']} +{f['additions']}/-{f['deletions']}")
    else:
        lines.append(f"_diff unavailable: {diff.get('unavailable')}_")
    return "\n".join(lines) + "\n"


def _cmd_export(args) -> int:
    import json as _json

    store = _store_for(args.db)
    row = store.get_run(args.run_id)
    if row is None:
        print(f"unknown run id: {args.run_id}", file=sys.stderr)
        return 1
    rec = _present_run_row(row)
    events = [{"id": e["id"], "kind": e["kind"], "payload": e["payload"], "ts": e["ts"]}
              for e in store.all_events(args.run_id)]
    diff = _collect_diff(row)
    if args.format == "markdown":
        out = _export_markdown(rec, events, diff)
    else:
        out = _json.dumps({"run": rec, "events": events, "diff": diff}, indent=2)
    if args.out:
        Path(args.out).write_text(out)
        print(f"wrote {args.out} ({len(out)} bytes)")
    else:
        print(out)
    return 0


def _cmd_stats(args) -> int:
    from .stats import compute_stats

    try:
        since = _parse_time(args.since) if args.since else None
        until = _parse_time(args.until) if args.until else None
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    store = _store_for(args.db)
    s = compute_stats(store, workspace_like=args.workspace, since=since, until=until)
    if not s["runs"]:
        print("no runs match")
        return 0
    print(f"runs: {s['runs']} (terminal: {s['terminal']})")
    print("by outcome: " + ", ".join(f"{k}={v}" for k, v in s["by_outcome"].items()))
    if s["terminal"]:
        print(f"success rate: {s['success_rate']:.0%}  avg iterations: {s['avg_iterations']:.1f}")
    if s["durations_n"]:
        print(f"avg duration: {s['avg_duration_s']:.0f}s over {s['durations_n']} finished runs")
    if s.get("avg_queue_wait_s") is not None:
        print(f"avg queue wait: {s['avg_queue_wait_s']:.0f}s over {s.get('queue_waits_n', 0)} started runs")
    if s["top_failing_steps"]:
        print("top failing steps: " + ", ".join(f"{x['step']}×{x['count']}" for x in s["top_failing_steps"]))
    tok = s["tokens"]
    if tok["in"] or tok["out"]:
        print(f"tokens: in={tok['in']} out={tok['out']}")
        print("tokens by model: " + ", ".join(f"{x['model']}={x['tokens']}" for x in tok["by_model"]))
        print("tokens by workspace:")
        for x in tok["by_workspace"]:
            print(f"  {x['tokens']:8}  {x['workspace']}")
    print("by workspace:")
    for x in s["by_workspace"]:
        print(f"  {x['runs']:4}  {x['workspace']}")
    return 0


def _cmd_prune(args) -> int:
    import re
    from datetime import datetime, timedelta, timezone

    if not args.older_than:
        print("refusing prune without --older-than (e.g. --older-than 30d)", file=sys.stderr)
        return 2
    m = re.fullmatch(r"(\d+)([dhm])", args.older_than.strip())
    if not m:
        print("--older-than expects e.g. 30d, 12h, 90m", file=sys.stderr)
        return 2
    n, unit = int(m.group(1)), m.group(2)
    delta = {"d": timedelta(days=n), "h": timedelta(hours=n), "m": timedelta(minutes=n)}[unit]
    cutoff = (datetime.now(timezone.utc) - delta).isoformat()
    store = _store_for(args.db)
    if not args.yes:
        # preview: count without deleting (transaction-free read)
        rows = store.list_runs_filtered(limit=100000)
        cand = [r for r in rows if r["outcome"] not in ("RUNNING", "QUEUED")
                and (r.get("finished_at") or r.get("created_at") or "") < cutoff]
        print(f"would delete {len(cand)} terminal runs older than {args.older_than} (events go with them)")
        print("re-run with --yes to delete")
        return 0
    n_runs, n_evs = store.delete_runs_older_than(cutoff)
    print(f"deleted {n_runs} runs and {n_evs} events older than {args.older_than}")
    return 0


def _cmd_cleanup_branches(args) -> int:
    from . import tools_git
    from .workspace import Workspace

    ws_path = Path(args.dir).expanduser()
    if not ws_path.is_dir() or not (ws_path / ".git").exists():
        print(f"invalid workspace: {args.dir} (not a git repository)", file=sys.stderr)
        return 2
    ws = Workspace(str(ws_path))
    branches = tools_git.list_agent_branches(ws, merged_only=not args.all_agent)
    if not branches:
        print("no stale agent/* branches")
        return 0
    for b in branches:
        print(f"  {b}")
    if not args.yes:
        print(f"would delete {len(branches)} branches; re-run with --yes to delete")
        return 0
    for b in branches:
        try:
            tools_git.delete_branch(ws, b)
            print(f"deleted {b}")
        except Exception as exc:
            print(f"failed {b}: {exc}", file=sys.stderr)
            return 1
    return 0


def _cmd_memory(args) -> int:
    store = _store_for(args.db)
    ws = str(Path(args.dir).expanduser().resolve())
    if args.forget is not None:
        if store.delete_memory(args.forget, ws):
            print(f"deleted memory entry {args.forget}")
            return 0
        print(f"unknown memory entry {args.forget} for {ws}", file=sys.stderr)
        return 1
    if args.clear_all:
        n = store.clear_memory(ws)
        print(f"cleared {n} memory entries for {ws}")
        return 0
    entries = store.list_memory(ws, limit=200)
    if not entries:
        print(f"no memory entries for {ws}")
        return 0
    for e in entries:
        tags = f" [{', '.join(e['tags'])}]" if e.get("tags") else ""
        print(f"#{e['id']} {e['created_at'][:16].replace('T', ' ')}{tags} (run {e.get('source_run') or '-'})")
        print(f"  {e['content']}")
    return 0


def _cmd_queue(args) -> int:
    """List QUEUED runs from a live service (--server) or a --db store."""
    import json as _json
    if getattr(args, "resume", None) is not None:
        if not getattr(args, "server", None):
            print("queue --resume requires --server (pauses live in the service process)", file=sys.stderr)
            return 2
        import os as _os2
        import urllib.request

        _headers = {"Content-Type": "application/json"}
        _tok = _os2.environ.get("DEV_SWARM_TOKEN") or ""
        if _tok:
            _headers["X-DevSwarm-Token"] = _tok
        _req = urllib.request.Request(
            f"{args.server.rstrip('/')}/queue/resume",
            data=_json.dumps({"workspace": args.resume}).encode(),
            headers=_headers, method="POST")
        try:
            with urllib.request.urlopen(_req, timeout=15) as resp:
                _result = _json.load(resp)
        except Exception as exc:
            print(f"cannot resume queue on {args.server}: {exc}", file=sys.stderr)
            return 1
        print(f"resumed {_result.get('resumed', 0)} queued run(s); "
              f"still paused: {_result.get('paused_workspaces', []) or 'none'}")
        return 0
    import urllib.request

    if getattr(args, "server", None):
        headers = {}
        import os as _os

        token = _os.environ.get("DEV_SWARM_TOKEN") or ""
        if token:
            headers["X-DevSwarm-Token"] = token
        req = urllib.request.Request(f"{args.server.rstrip('/')}/queue", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                entries = _json.load(resp).get("queue", [])
        except Exception as exc:
            print(f"cannot fetch queue from {args.server}: {exc}", file=sys.stderr)
            return 1
    else:
        store = _store_for(args.db)
        rows = store.list_runs_filtered(outcome="QUEUED", limit=100000)
        rows.reverse()  # FIFO: oldest first
        per_ws: dict[str, int] = {}
        entries = []
        for r in rows:
            per_ws[r["workspace_dir"]] = per_ws.get(r["workspace_dir"], 0) + 1
            entries.append({"run_id": r["run_id"], "workspace": r["workspace_dir"],
                            "task": (r.get("task") or "")[:80],
                            "position_in_workspace": per_ws[r["workspace_dir"]],
                            "enqueued_at": r.get("created_at")})
    if not entries:
        print("queue empty")
        return 0
    for e in entries:
        print(f"#{e['position_in_workspace']} {e['run_id']} {e.get('workspace', '')} "
              f"{str(e.get('enqueued_at') or '')[:19].replace('T', ' ')} {str(e.get('task') or '')[:60]}")
    return 0
