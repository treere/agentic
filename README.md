# dev-swarm

Observable team of [pydantic-ai](https://ai.pydantic.dev/) agents that turn a task + a target
repo directory into a validated, committed change.

Pipeline: `PLAN → IMPLEMENT → TEST → REVIEW → INTEGRATE → DONE`, with bounded retries
(test/review failures loop back to implement, max N iterations).

## Setup

Requires Python ≥ 3.10 and git.

```bash
pip install -e ".[dev]"
```

Model credentials: pass `--model` (any pydantic-ai model string, e.g.
`openai:gpt-4o-mini`) with the provider key in the environment. Without `--model`
agents use a deterministic heuristic fallback (records the run in `AGENT_RUN.md`
so the pipeline stays observable end-to-end).

Observability: set `LOGFIRE_TOKEN` to send traces to Pydantic Logfire;
otherwise spans/events go to stdlib logging.

## Usage

```bash
# Run a task against a repo (commits on a task branch; no push by default)
dev-swarm run --task "Add retry to the API client" --dir /path/to/repo \
  --verify-cmd "pytest -q" --verify-cmd "ruff check ."

# With a real model + push enabled
dev-swarm run --task "..." --dir /path/to/repo --model openai:gpt-4o-mini --push

# Inspect a finished run
dev-swarm status <run-id>
```

## Service + web UI

Start the service (API + dashboard + background execution):

```bash
dev-swarm serve --port 8765 --db .dev_swarm.db
# dashboard: http://127.0.0.1:8765/
```

From another terminal, submit work and watch it live:

```bash
dev-swarm submit --task "Fix the typo" --dir /path/to/repo \
  --server http://127.0.0.1:8765 --verify-cmd "pytest -q"
# → submitted run 766886d5dc13

dev-swarm watch 766886d5dc13 --server http://127.0.0.1:8765
```

HTTP endpoints (same contracts, JSON):

| Method | Path | Result |
|---|---|---|
| `POST` | `/runs` | `202` + `run_id` (async); `422` bad workspace; `409` workspace busy |
| `GET` | `/runs` | run summaries, newest first |
| `GET` | `/runs/{id}` | full record (phases, verdicts, branch/commit) or `404` |
| `GET` | `/runs/{id}/events` | SSE: replayed + live events, closes at outcome; `404` unknown |
| `GET` | `/` | dashboard (runs table + detail with phase timeline, live via SSE) |

Security notes: `serve` binds localhost by default and has **no auth** — exposing
`--host 0.0.0.0` is explicitly opt-in and insecure. Same agent safety as the CLI
applies (workspace lock, task branches, no default-branch push).

Programmatic use:

```python
from dev_swarm import run_task
from dev_swarm.models import RunConfig

result = run_task("Fix the typo", "/path/to/repo",
                  RunConfig(verify_commands=[["pytest", "-q"]]))
print(result.outcome, result.integration.branch)
```

## Safety

- All file/shell/git operations are bound to `--dir`; path escapes are rejected.
- Commands run with cwd forced to the workspace + timeout.
- Commits land on `agent/<run-id>-<slug>`; push to `main`/`master` is refused
  and push is off unless `--push` is given.
- Secrets are redacted from traces/logs.

## Layout

- `dev_swarm/models.py` — typed contracts
- `dev_swarm/workspace.py`, `tools_fs.py`, `tools_cmd.py`, `tools_git.py` — scoped tooling
- `dev_swarm/agents/` — planner/coder/tester/reviewer/integrator
- `dev_swarm/orchestrator.py` — state machine + retry budget + workspace lock
- `dev_swarm/api.py` — `run_task()` core entry
- `dev_swarm/cli.py` — CLI
