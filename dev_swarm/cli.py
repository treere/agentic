"""Thin CLI over the core entry."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

from .api import load_run, run_task
from .models import RunConfig


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dev-swarm", description="Observable dev-agent swarm (pydantic-ai).")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="Run a task against a workspace.")
    r.add_argument("--task", required=True, help="Problem/card description.")
    r.add_argument("--dir", required=True, help="Target git repository directory.")
    r.add_argument("--max-iterations", type=int, default=3)
    r.add_argument("--timeout", type=float, default=120.0)
    r.add_argument("--push", action="store_true", help="Allow push of the task branch (default: commit only).")
    r.add_argument("--open-pr", action="store_true", help="Open a PR after a successful run (requires --push).")
    r.add_argument("--worktree", action="store_true", help="Run in an isolated git worktree (parallel-safe).")
    r.add_argument("--skip-approvals", action="store_true", help="Auto-approve pipeline approval gates (recorded as events).")
    r.add_argument("--task-kind", choices=["auto", "bugfix", "feature", "refactor", "docs", "chore"],
                   default="auto", help="Force task classification for when-routing (default: auto).")
    r.add_argument("--base-branch", default="", help="Start from this branch (default: project config or current HEAD).")
    r.add_argument("--model", default=None, help="pydantic-ai model string (unset = heuristic fallback).")
    r.add_argument("--store-dir", default=".dev_swarm_runs")
    r.add_argument("--config", default=None, help="Pipeline config file or .devswarm/ dir (default: auto-discover, else built-in).")
    r.add_argument("--env-file", default=None, help="Load env vars from this file (keys never override real env).")
    r.add_argument("--db", default=None, help="Service store DB to seed project memory from (read-only).")

    s = sub.add_parser("status", help="Show a recorded run result.")
    s.add_argument("run_id")
    s.add_argument("--store-dir", default=".dev_swarm_runs")

    v = sub.add_parser("serve", help="Start the HTTP service + web UI.")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--db", default=".dev_swarm.db", help="SQLite store path.")
    v.add_argument("--workers", type=int, default=4)
    v.add_argument("--config", default=None, help="Pipeline config file or .devswarm/ dir (default: auto-discover, else built-in).")
    v.add_argument("--env-file", default=None, help="Load env vars from this file (keys never override real env).")
    v.add_argument("--allowed-root", action="append", default=[],
                   help="Restrict POST /runs workspaces to this root. Repeatable.")

    g = sub.add_parser("validate-config", help="Check a TOML pipeline config file without running anything.")
    g.add_argument("file")

    n = sub.add_parser("init", help="Scaffold a .devswarm/ project directory.")
    n.add_argument("--dir", required=True, help="Target git repository directory.")
    n.add_argument("--force", action="store_true", help="Overwrite an existing .devswarm/ or devswarm.toml.")

    b = sub.add_parser("submit", help="Submit a task to a running service (returns immediately).")
    b.add_argument("--task", required=True)
    b.add_argument("--dir", required=True)
    b.add_argument("--server", default="http://127.0.0.1:8765")
    b.add_argument("--max-iterations", type=int, default=3)
    b.add_argument("--push", action="store_true")
    b.add_argument("--open-pr", action="store_true")
    b.add_argument("--worktree", action="store_true")
    b.add_argument("--skip-approvals", action="store_true")
    b.add_argument("--task-kind", choices=["auto", "bugfix", "feature", "refactor", "docs", "chore"],
                   default="auto")
    b.add_argument("--base-branch", default="")
    b.add_argument("--model", default=None)

    ap = sub.add_parser("approve", help="Resolve an approval gate of a service run.")
    ap.add_argument("run_id")
    ap.add_argument("--reject", action="store_true", help="Reject instead of approve.")
    ap.add_argument("--server", default="http://127.0.0.1:8765")

    w = sub.add_parser("watch", help="Stream a service run's events until it finishes.")
    w.add_argument("run_id")
    w.add_argument("--server", default="http://127.0.0.1:8765")

    h = sub.add_parser("history", help="Browse recorded runs (service store).")
    h.add_argument("run_id", nargs="?", default=None, help="Show one run's timeline.")
    h.add_argument("--db", default=".dev_swarm.db")
    h.add_argument("--outcome", default=None, help="Filter: DONE/FAILED/CANCELLED/...")
    h.add_argument("--workspace", default=None, help="Substring filter on workspace path.")
    h.add_argument("--task", default=None, help="Substring filter on task text.")
    h.add_argument("--since", default=None, help="ISO time or Nd/Nh/Nm ago.")
    h.add_argument("--until", default=None, help="ISO time or Nd/Nh/Nm ago.")
    h.add_argument("--limit", type=int, default=50)

    x = sub.add_parser("export", help="Export a run's post-mortem bundle.")
    x.add_argument("run_id")
    x.add_argument("--db", default=".dev_swarm.db")
    x.add_argument("--format", choices=["json", "markdown"], default="json")
    x.add_argument("--out", default=None, help="Write to file instead of stdout.")

    t = sub.add_parser("stats", help="Aggregate statistics over recorded runs.")
    t.add_argument("--db", default=".dev_swarm.db")
    t.add_argument("--workspace", default=None)
    t.add_argument("--since", default=None)
    t.add_argument("--until", default=None)

    pr = sub.add_parser("prune", help="Delete old terminal runs (preview unless --yes).")
    pr.add_argument("--db", default=".dev_swarm.db")
    pr.add_argument("--older-than", default=None, help="e.g. 30d (required).")
    pr.add_argument("--yes", action="store_true", help="Actually delete (default: preview only).")

    cb = sub.add_parser("cleanup-branches", help="Delete stale local agent/* branches (preview unless --yes).")
    cb.add_argument("--dir", required=True, help="Target git repository directory.")
    cb.add_argument("--all-agent", action="store_true", help="Include unmerged agent/* branches too.")
    cb.add_argument("--yes", action="store_true", help="Actually delete (default: preview only).")

    mc = sub.add_parser("mcp", help="Run the MCP control server (stdio by default).")
    mc.add_argument("--db", default=".dev_swarm.db")
    mc.add_argument("--allowed-root", action="append", default=[])
    mc.add_argument("--config", default=None)
    mc.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    mc.add_argument("--host", default="127.0.0.1")
    mc.add_argument("--port", type=int, default=8766)
    return p


def _stdin_approval_waiter(run_id: str, step) -> str:
    """Foreground prompt at an approval gate; EOF defaults to reject."""
    print(f"\nApproval required before step {step.name!r} (run {run_id}).", flush=True)
    while True:
        try:
            answer = input("[a]pprove / [r]eject: ").strip().lower()
        except EOFError:
            return "reject"
        if answer in ("a", "approve", ""):
            return "approve"
        if answer in ("r", "reject"):
            return "reject"
        print("please answer 'a' or 'r'")


def _token_headers() -> dict[str, str]:
    token = os.environ.get("DEV_SWARM_TOKEN") or ""
    return {"X-DevSwarm-Token": token} if token else {}


def _store_for(db: str) -> "RunStore":
    from .store import RunStore

    return RunStore(db)


def _parse_time(value: str) -> str:
    from .stats import parse_time

    return parse_time(value)


def _present_run_row(row: dict) -> dict:
    from .service import _present_run

    return _present_run(dict(row))


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "serve":
        import uvicorn  # type: ignore

        from .dotenv import ensure_env
        from .service import create_app

        ensure_env(args.env_file, None)

        if args.host not in ("127.0.0.1", "localhost", "::1") and not os.environ.get("DEV_SWARM_TOKEN"):
            print("refusing non-loopback bind without DEV_SWARM_TOKEN set "
                  "(the API submits runs that execute commands in workspaces)",
                  file=sys.stderr)
            return 2
        print(f"serving dev-swarm on http://{args.host}:{args.port} (db={args.db})")
        try:
            app = create_app(args.db, pool_size=args.workers, config_path=args.config,
                             allowed_roots=args.allowed_root)
        except RuntimeError as exc:
            print(f"invalid config: {exc}", file=sys.stderr)
            return 2
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0
    if args.cmd == "validate-config":
        from .config import load_pipeline

        try:
            cfg = load_pipeline(args.file, source=args.file)
        except (ValueError, OSError) as exc:
            print(f"invalid: {exc}", file=sys.stderr)
            return 1
        print(f"valid: {len(cfg.agents)} agents, {len(cfg.steps)} steps, done_when={cfg.done_when.model_dump()}")
        for w in cfg.warnings:
            print(f"warning: {w}")
        return 0
    if args.cmd == "init":
        from .config import DEFAULT_SYSTEM_PROMPTS, PROJECT_FILENAME

        ws = Path(args.dir).expanduser()
        if not ws.is_dir():
            print(f"invalid workspace: {args.dir} (does not exist)", file=sys.stderr)
            return 2
        if not (ws / ".git").exists():
            print(f"invalid workspace: {args.dir} (not a git repository)", file=sys.stderr)
            return 2
        dest_dir = ws / ".devswarm"
        legacy = ws / PROJECT_FILENAME
        if (dest_dir.exists() or legacy.exists()) and not args.force:
            have = dest_dir if dest_dir.exists() else legacy
            print(f"refusing to overwrite existing {have} (use --force)", file=sys.stderr)
            return 1
        from importlib import resources

        default = (resources.files("dev_swarm") / "default_pipeline.toml").read_text()
        header = (
            "# devswarm pipeline for this project (auto-discovered).\n"
            "# Precedence: explicit --config flag > this directory > devswarm.toml > built-in default.\n"
            "# Check it with: dev-swarm validate-config .devswarm\n"
            "# MCP servers (optional): declare once, attach per agent with mcp = [\"name\"].\n"
            '# [mcp.servers.github]\n# command = "docker"\n'
            '# args = ["run", "-i", "--rm", "ghcr.io/github/github-mcp-server", "stdio"]\n'
            '# tools = ["list_issues"]  # omit to allow all server tools\n\n'
        )
        body = default
        agents_dir = dest_dir / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        for role in ("planner", "coder", "tester", "reviewer", "integrator"):
            prompt = DEFAULT_SYSTEM_PROMPTS[role]
            (agents_dir / f"{role}.md").write_text(prompt + "\n")
            line = f'system_prompt = "{prompt}"'
            if line in body:
                body = body.replace(line, f'system_prompt_file = "agents/{role}.md"', 1)
        (dest_dir / "pipeline.toml").write_text(header + body)
        example = dest_dir / "skills" / "example"
        example.mkdir(parents=True, exist_ok=True)
        (example / "SKILL.md").write_text(
            "# Example skill\n\n"
            "Skills are markdown packs an agent reads as part of its system prompt.\n"
            "Attach with `skills = [\"example\"]` on any agent.\n\n"
            "Write conventions, checklists, or domain knowledge here.\n"
        )
        print(f"wrote {dest_dir}/pipeline.toml + agents/*.md + skills/example/SKILL.md")
        return 0
    if args.cmd == "submit":
        if not Path(args.dir).expanduser().is_dir():
            print(f"invalid workspace: {args.dir} (does not exist)", file=sys.stderr)
            return 2
        body = json.dumps({
            "task": args.task, "workspace_dir": args.dir,
            "max_iterations": args.max_iterations,
            "allow_push": args.push, "open_pr": args.open_pr, "worktree": args.worktree,
            "skip_approvals": args.skip_approvals,
            "task_kind": args.task_kind,
            "base_branch": args.base_branch,
            "model": args.model,
        }).encode()
        try:
            req = urllib.request.Request(
                f"{args.server}/runs", data=body,
                headers={"Content-Type": "application/json", **_token_headers()},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                run_id = json.load(resp)["run_id"]
        except urllib.error.HTTPError as exc:
            print(f"submit failed ({exc.code}): {exc.read().decode()[:300]}", file=sys.stderr)
            return 1
        except OSError as exc:
            print(f"cannot reach server {args.server}: {exc}", file=sys.stderr)
            return 1
        print(f"submitted run {run_id}")
        return 0
    if args.cmd == "watch":
        outcome = _watch(args.server.rstrip("/"), args.run_id)
        return 0 if outcome == "DONE" else 1
    if args.cmd == "approve":
        decision = "reject" if args.reject else "approve"
        body = json.dumps({"decision": decision}).encode()
        req = urllib.request.Request(
            f"{args.server.rstrip('/')}/runs/{args.run_id}/approve", data=body,
            headers={"Content-Type": "application/json", **_token_headers()})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                json.load(resp)
        except urllib.error.HTTPError as exc:
            print(f"approve failed ({exc.code}): {exc.read().decode()[:300]}", file=sys.stderr)
            return 1
        except OSError as exc:
            print(f"cannot reach server {args.server}: {exc}", file=sys.stderr)
            return 1
        print(f"{decision}d run {args.run_id}" if decision == "approve" else f"rejected run {args.run_id}")
        return 0
    if args.cmd == "history":
        return _cmd_history(args)
    if args.cmd == "export":
        return _cmd_export(args)
    if args.cmd == "stats":
        return _cmd_stats(args)
    if args.cmd == "prune":
        return _cmd_prune(args)
    if args.cmd == "cleanup-branches":
        return _cmd_cleanup_branches(args)
    if args.cmd == "mcp":
        from .mcp_server import MCPUnavailable, serve

        try:
            serve(db=args.db, allowed_roots=args.allowed_root or None, config_path=args.config,
                  transport=args.transport, host=args.host, port=args.port)
        except MCPUnavailable as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except (RuntimeError, ValueError) as exc:
            print(f"invalid configuration: {exc}", file=sys.stderr)
            return 2
        return 0
    if args.cmd == "status":
        try:
            res = load_run(args.run_id, args.store_dir)
        except Exception:
            print(f"unknown run id: {args.run_id}", file=sys.stderr)
            return 2
        print(f"run {res.run_id}: {res.outcome} (phase={res.phase.value}, iterations={res.iterations})")
        print(f"task: {res.task}")
        print(f"phases: {' -> '.join(res.phase_history)}")
        if res.integration and res.integration.branch:
            print(f"branch: {res.integration.branch} commit: {res.integration.commit} pushed: {res.integration.pushed}")
        if res.error:
            print(f"error: {res.error}")
        return 0 if res.outcome == "DONE" else 1

    # run: validate workspace before touching anything.
    ws = Path(args.dir).expanduser()
    if not ws.is_dir():
        print(f"invalid workspace: {args.dir} (does not exist)", file=sys.stderr)
        return 2
    if not (ws / ".git").exists():
        print(f"invalid workspace: {args.dir} (not a git repository)", file=sys.stderr)
        return 2
    from .dotenv import ensure_env

    ensure_env(args.env_file, str(ws))
    try:
        config = RunConfig(
            max_iterations=args.max_iterations,
            command_timeout=args.timeout,
            allow_push=args.push, open_pr=args.open_pr, worktree=args.worktree,
            skip_approvals=args.skip_approvals,
            task_kind=args.task_kind,
            base_branch=args.base_branch,
            model=args.model,
            store_dir=args.store_dir,
        )
    except ValueError as exc:
        print(f"invalid run options: {exc}", file=sys.stderr)
        return 2
    try:
        from .config import resolve_pipeline

        pipeline, source = resolve_pipeline(args.config, str(ws))
    except (ValueError, OSError) as exc:
        print(f"invalid config: {exc}", file=sys.stderr)
        return 2
    digest = ""
    if getattr(args, "db", None):
        from .memory import digest_from_db

        digest = digest_from_db(args.db, str(ws))
    waiter = (lambda _rid, _step: "auto_approve") if args.skip_approvals else _stdin_approval_waiter
    res = run_task(args.task, str(ws), config, pipeline=pipeline, pipeline_source=source,
                   memory_digest=digest, approval_waiter=waiter)
    print(f"run {res.run_id}: {res.outcome} (iterations={res.iterations})")
    print(f"phases: {' -> '.join(res.phase_history)}")
    if res.integration and res.integration.branch:
        print(f"branch: {res.integration.branch} commit: {res.integration.commit}")
    if res.error:
        print(f"error: {res.error}", file=sys.stderr)
    return 0 if res.outcome == "DONE" else 1


def _watch(server: str, run_id: str) -> str:
    """Stream SSE events to the terminal; return the final outcome."""
    import urllib.error

    url = f"{server}/runs/{run_id}/events"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=_token_headers()),
                                    timeout=None) as resp:
            for raw in resp:
                line = raw.decode(errors="replace").strip()
                if line.startswith("data: ") and line != "data: {}":
                    print(line[len("data: "):], flush=True)
    except urllib.error.HTTPError as exc:
        print(f"watch failed ({exc.code})", file=sys.stderr)
        return "FAILED"
    except OSError as exc:
        print(f"connection lost: {exc}", file=sys.stderr)
    try:
        with urllib.request.urlopen(
                urllib.request.Request(f"{server}/runs/{run_id}", headers=_token_headers()),
                timeout=15) as resp:
            final = json.load(resp)
            print(f"run {run_id}: {final['outcome']}")
            return str(final["outcome"])
    except Exception:
        return "FAILED"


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
        import json as _json

        from . import tools_git
        from .workspace import Workspace

        integration = row.get("integration")
        if isinstance(integration, str):
            integration = _json.loads(integration) if integration else None
        branch = (integration or {}).get("branch")
        if not branch:
            return {"unavailable": "no committed branch"}
        ws = Workspace(row["workspace_dir"])
        d = tools_git.branch_diff(ws, branch, base_ref=(integration or {}).get("base_commit") or "")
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
        cand = [r for r in rows if r["outcome"] != "RUNNING"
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


if __name__ == "__main__":
    raise SystemExit(main())
