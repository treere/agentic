"""Thin CLI over the core entry."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .api import load_run, run_task
from .models import RunConfig


def _parse_verify(values: list[str] | None) -> list[list[str]]:
    out: list[list[str]] = []
    for v in values or []:
        out.append(v.split())
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dev-swarm", description="Observable dev-agent swarm (pydantic-ai).")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="Run a task against a workspace.")
    r.add_argument("--task", required=True, help="Problem/card description.")
    r.add_argument("--dir", required=True, help="Target git repository directory.")
    r.add_argument("--verify-cmd", action="append", default=[],
                   help='Verification command, e.g. --verify-cmd "pytest -q". Repeatable.')
    r.add_argument("--max-iterations", type=int, default=3)
    r.add_argument("--timeout", type=float, default=120.0)
    r.add_argument("--push", action="store_true", help="Allow push of the task branch (default: commit only).")
    r.add_argument("--model", default=None, help="pydantic-ai model string (unset = heuristic fallback).")
    r.add_argument("--store-dir", default=".dev_swarm_runs")

    s = sub.add_parser("status", help="Show a recorded run result.")
    s.add_argument("run_id")
    s.add_argument("--store-dir", default=".dev_swarm_runs")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
        verify_commands=_parse_verify(args.verify_cmd),
        max_iterations=args.max_iterations,
        command_timeout=args.timeout,
        allow_push=args.push,
        model=args.model,
        store_dir=args.store_dir,
    )
    res = run_task(args.task, str(ws), config)
    print(f"run {res.run_id}: {res.outcome} (iterations={res.iterations})")
    print(f"phases: {' -> '.join(res.phase_history)}")
    if res.integration and res.integration.branch:
        print(f"branch: {res.integration.branch} commit: {res.integration.commit}")
    if res.error:
        print(f"error: {res.error}", file=sys.stderr)
    return 0 if res.outcome == "DONE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
