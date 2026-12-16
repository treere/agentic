"""Thin CLI over the core entry."""

from __future__ import annotations

import argparse
import json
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
    r.add_argument("--model", default=None, help="pydantic-ai model string (unset = heuristic fallback).")
    r.add_argument("--store-dir", default=".dev_swarm_runs")
    r.add_argument("--config", default=None, help="Pipeline config file or .devswarm/ dir (default: auto-discover, else built-in).")

    s = sub.add_parser("status", help="Show a recorded run result.")
    s.add_argument("run_id")
    s.add_argument("--store-dir", default=".dev_swarm_runs")

    v = sub.add_parser("serve", help="Start the HTTP service + web UI.")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--db", default=".dev_swarm.db", help="SQLite store path.")
    v.add_argument("--workers", type=int, default=4)
    v.add_argument("--config", default=None, help="Pipeline config file or .devswarm/ dir (default: auto-discover, else built-in).")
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
    b.add_argument("--model", default=None)

    w = sub.add_parser("watch", help="Stream a service run's events until it finishes.")
    w.add_argument("run_id")
    w.add_argument("--server", default="http://127.0.0.1:8765")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "serve":
        import uvicorn  # type: ignore

        from .service import create_app

        print(f"serving dev-swarm on http://{args.host}:{args.port} (db={args.db})")
        try:
            app = create_app(args.db, config_path=args.config, allowed_roots=args.allowed_root)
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
            "allow_push": args.push, "model": args.model,
        }).encode()
        try:
            req = urllib.request.Request(
                f"{args.server}/runs", data=body,
                headers={"Content-Type": "application/json"},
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
    config = RunConfig(
        max_iterations=args.max_iterations,
        command_timeout=args.timeout,
        allow_push=args.push,
        model=args.model,
        store_dir=args.store_dir,
    )
    try:
        from .config import resolve_pipeline

        pipeline, source = resolve_pipeline(args.config, str(ws))
    except (ValueError, OSError) as exc:
        print(f"invalid config: {exc}", file=sys.stderr)
        return 2
    res = run_task(args.task, str(ws), config, pipeline=pipeline, pipeline_source=source)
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
        with urllib.request.urlopen(url, timeout=None) as resp:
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
        with urllib.request.urlopen(f"{server}/runs/{run_id}", timeout=15) as resp:
            final = json.load(resp)
            print(f"run {run_id}: {final['outcome']}")
            return str(final["outcome"])
    except Exception:
        return "FAILED"


if __name__ == "__main__":
    raise SystemExit(main())
