# dev-swarm

Observable team of [pydantic-ai](https://ai.pydantic.dev/) agents that turn a task + a target
repo directory into a validated, committed change.

Pipeline: `PLAN → IMPLEMENT → TEST → REVIEW → INTEGRATE → DONE`, with bounded retries
(test/review failures loop back to implement, max N iterations).

## Setup

Requires Python ≥ 3.11 and git.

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
# Verification lives in the pipeline TOML (see below). Minimal one:
cat > verify.toml << 'EOF'
[[agents]]
name = "tester"
role = "tester"

[[steps]]
name = "verify"
uses = "agent.tester"
argv = ["pytest", "-q"]

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
EOF

# Run a task against a repo (commits on a task branch; no push by default)
dev-swarm run --task "Add retry to the API client" --dir /path/to/repo \
  --config verify.toml

# With a real model + push enabled (model can also be set per-agent in TOML)
dev-swarm run --task "..." --dir /path/to/repo --model openai:gpt-4o-mini --push \
  --config verify.toml

# Deterministic gates (lint/format) are plain command steps in the same file:
# [[steps]]
# name = "lint"
# uses = "command"
# argv = ["ruff", "check", "."]
# verify = true   # counts as verification passed for done_when.tests_passed

# Inspect a finished run
dev-swarm status <run-id>
```

## Service + web UI

Start the service (API + dashboard + background execution):

```bash
dev-swarm serve --port 8765 --db .dev_swarm.db
# dashboard: http://127.0.0.1:8765/
# --workers N: parallel run threads in the executor pool (default 4)
```

Binding beyond loopback (e.g. `--host 0.0.0.0` for LAN access from a phone)
requires `DEV_SWARM_TOKEN` — the service refuses to start without it. With a
token set, API routes need the `X-DevSwarm-Token` header (the CLI sends it
automatically from the same env var; the dashboard picks it up once from
`http://<host>:8765/?token=<token>` and stores it locally).

From another terminal, submit work and watch it live:

```bash
dev-swarm submit --task "Fix the typo" --dir /path/to/repo \
  --server http://127.0.0.1:8765
# → submitted run 766886d5dc13 (verification comes from the server's --config)

dev-swarm watch 766886d5dc13 --server http://127.0.0.1:8765
```

HTTP endpoints (same contracts, JSON):

| Method | Path | Result |
|---|---|---|
| `POST` | `/runs` | `202` + `run_id` (async); `422` bad workspace; `409` workspace busy |
| `GET` | `/runs` | run summaries, newest first (`?workspace=<abs-path>` scopes it) |
| `GET` | `/runs/{id}` | full record (phases, verdicts, branch/commit) or `404` |
| `GET` | `/runs/{id}/events` | SSE: replayed + live events, closes at outcome; `404` unknown |
| `GET` | `/runs/{id}/diff` | branch diff (stat + patch, truncated) or `404`/`409` |
| `DELETE` | `/runs/{id}` | cancel an active run (`202` winding down, `404`, `409`) |
| `GET` | `/runs/events` | multiplexed live stream of the runs list (replaces list polling; `?workspace=` scopes it) |
| `GET` | `/projects` | discovered projects (scan of allowed roots + history) with run summaries |
| `GET` | `/projects/{id}/config` | effective project config (secret-redacted) + component files |
| `GET`/`DELETE` | `/projects/{id}/memory[/{entry_id}]` | list project memory entries / delete one |
| `POST` | `/runs/{id}/retry` | resubmit a finished run with its stored parameters (`202`) |
| `POST` | `/runs/{id}/approve` | resolve a human approval gate |
| `GET` | `/queue` | queued runs (per-workspace FIFO backlog) |
| `POST` | `/runs/{id}/promote` | move a queued run to the front of its workspace queue |
| `GET` | `/health` | liveness + executor stats |
| `GET` | `/` | dashboard + `/styles.css`, `/app.js` (no build, no dependencies) |

The dashboard: top bar with live connection dot and Projects/Runs tabs,
projects view (cards sorted by last activity, zero-run repos included),
per-project view (its runs only + New task scoped to it), runs view (search,
status chips, relative times, durations), run detail with phase stepper and
Overview/Events/Diff tabs (live tail with autoscroll and kind filter, copy
buttons), submit modal (project picker or locked project context), inline
retry/cancel with toasts, a queue panel (promote/edit/cancel for
queued runs), dark/light toggle.
Deep links work (`#/projects/<id>`, `#/runs/<id>`).

Security notes: `serve` binds localhost by default and has **no auth** — exposing
`--host 0.0.0.0` is explicitly opt-in and insecure. Same agent safety as the CLI
applies (workspace lock, task branches, no default-branch push).

For LAN use, restrict which directories the service may touch:

```bash
dev-swarm serve --host 0.0.0.0 --port 8765 \
  --allowed-root /home/you/projects --allowed-root /tmp/demo
```

Submits outside the roots are rejected (`422`). Without `--allowed-root`
everything is accepted as before (with a loud startup warning).

## Driving runs from the dashboard

Open the **New run** section at the top of the page: fill task, workspace,
model, iterations and push flag (verification comes from the server's pipeline
config), then submit — the page jumps to the live run detail. Finished runs show **Retry with same parameters**
(resubmits the exact stored request) and **Show diff** (branch diff vs base,
truncated over ~100KB). The Overview tab lists every agent step with its model
and wall time.

## History & post-mortem (service store)

Every service run is recorded in `.dev_swarm.db` (runs + events). Query and
analyze it later:

```bash
dev-swarm history --outcome FAILED --workspace myproj --since 7d
dev-swarm history <run-id>            # timeline with phases, verdicts, models
dev-swarm export <run-id> --format markdown --out postmortem.md
dev-swarm stats --workspace myproj    # success rate, avg iters/duration, top failing steps
dev-swarm prune --older-than 90d      # preview; add --yes to actually delete
dev-swarm queue --db .dev_swarm.db     # runs waiting in the execution queue (or --server URL)
dev-swarm config --dir /path/to/repo   # effective config for a workspace (--raw adds component files)
dev-swarm memory --dir /path/to/repo   # list project memory (--forget ID / --clear-all to prune)
```

Agent steps record their effective model (`heuristic` when no model is set),
wall time, and provider-reported token usage (input/output) when available, so
post-mortems show who did what, with what, how long it took, and what it cost
in tokens. Old events without the fields render as `unknown`. A run can cap
itself with `max_tokens` (submit body / `RunConfig`, 0 = unlimited): crossing
the budget between steps ends it FAILED with a clear error. Workspace `.env`
files are applied per run (snapshot + restore): one project's secrets never
leak into another project's runs in the same service process.

Active runs show a **Cancel run** button (`DELETE /runs/{id}`): cancellation is
cooperative — the run stops at the next safe point (a long verify command is
aborted promptly, an in-flight model call finishes first) and is recorded as
`CANCELLED` with partial history. The task branch and any uncommitted changes
are left as-is and reported in the record; the workspace lock is released so a
corrected retry can start immediately. P1 (submit/retry/diff) came first
deliberately — cancel needed the execution core, not just the UI.

## Publication: PRs, worktrees, branch cleanup

A finished run commits on its task branch (`agent/<run-id>-<slug>`). To go
further, at submit time (UI checkboxes or CLI flags):

- `--push` pushes the task branch (never the default branch, by policy).
- `--open-pr` (needs push) then opens a PR via `gh`/`glab` when available;
  the PR URL lands on the run record/UI. Tooling failures only warn — the
  commit always stands.
- `--worktree` runs in an isolated `git worktree` on the task branch and
  removes it afterwards, so two runs can work the same repo in parallel
  without lock contention. Don't mix modes concurrently on one repo.
- `--base-branch NAME` starts from that branch instead of current HEAD:
  in a worktree it is the worktree's start point; in-place it checks the
  branch out first (refusing on a dirty tree). Projects can also declare
  defaults in the pipeline TOML — not every project supports worktrees:

```toml
[project]
worktree_supported = false   # forbid worktrees for this project (422 on request)
worktree_default = true      # runs default to worktree mode
commit_to_base = true        # integrate commits directly on the current branch (no task branch; worktrees forbidden)
cleanup_on_failure = true    # stash leftovers after FAILED/CANCELLED in-place runs so the next run starts clean
pause_queue_on_failure = true # pause this workspace's queue after a FAILED run until resumed
on_failure = ["python3", "scripts/on_failure.py"]  # optional argv hook on non-DONE runs, before the queue advances
base_branch = "main"         # default starting branch (blank = current HEAD)
auto_merge_below = "off"       # auto-merge when reviewer risk is below this: off|low|medium|high (never implicit main/master)
coder_check = ["npx", "tsc", "--noEmit"]  # optional argv the coder may run via its run_check tool
coder_write_tools = true       # optional: coder writes files incrementally via a native write_file tool
reasoning_effort = "high"      # optional: forwarded as a model setting (per-agent override available)
history_summary_refresh_turns = 10  # summarize strategy: aged turns before rebuilding the summary
history_summary_model = "custom:cheap-model"  # optional summarizer model override (default: run model)
```

`commit_to_base = true` is for single-branch/personal repos: the integrator
commits on whatever branch is current (no `agent/*` branch is created, no PR
is opened, and pushing main/master stays refused — the commit lands
locally). Submit with a clean tree: `commit_all` sweeps in everything
uncommitted, including changes that were not made by the run.

With `coder_check`, the coder gets a bounded `run_check` tool (the project argv above,
output capped and redacted) to verify its tree mid-task. With `coder_write_tools = true`
it also gets a native `write_file` tool (escape-safe, `.git` rejected, size-capped) and
can write → check → fix within one call; changed files are then derived from git status.
Off by default, edits land via atomic structured patches (all-or-nothing, with a
whitespace-tolerant unique-match fallback when the anchor text drifts).
Write/check eligibility defaults to the built-in `coder` agent only; another
coder-role agent opts in (or the built-in coder opts out) with per-agent
`write_tools = true|false` in its `[[agents]]` block.

Submit-time values win over `[project]` defaults; requesting a worktree on a
project that forbids them is rejected before anything runs.

```bash
dev-swarm run --task "..." --dir ./repo --push --open-pr
dev-swarm run --task "..." --dir ./repo --worktree
dev-swarm cleanup-branches --dir ./repo            # preview stale agent/* branches
dev-swarm cleanup-branches --dir ./repo --yes      # delete merged ones
```

## Pipeline configuration

`run` and `serve` accept `--config pipeline.toml` to reshape the team and the
process without touching Python. Without it, the built-in flow runs unchanged.
Verification lives in the pipeline: the tester agent runs its step's `argv`,
and `command` steps with `verify = true` also count (`done_when.tests_passed`).

```toml
[[agents]]
name = "reviewer"
role = "reviewer"
purpose = "Block anything that is not minimal and verified."
system_prompt = "You are a merciless reviewer. When in doubt, reject."
tools = ["read", "git_read"]   # vocabulary: read, write, command, git_read, git_write
```

What agents see on retry: the coder gets a structured brief, not a bare error
— latest failure line, the full rejecting verdict (comments + requested
changes), the last test output, recent command outputs, then older failures
newest-first, all within a bounded budget. Command step output is captured and
handed forward the same way; secrets are redacted before entering prompts.

Memory across runs: at submit, the service builds a bounded digest (last 5
terminal runs for that workspace: date, task, outcome, failing step/error;
≤2k chars, redacted) and injects it into the planner prompt and the coder
brief — never the reviewer. CLI runs can opt in with
`dev-swarm run --db .dev_swarm.db` to reuse a service store read-only.

### Long runs: shared context, compaction, queue resume

- **Context pack**: after planning, the run builds one bounded pack (file tree plus
  capped, redacted contents of the planner's `files_to_touch`) shared by the planner,
  the coder brief and the reviewer prompt — each role does not re-explore the repo.
- **History compaction**: stored histories handed to the next attempt are bounded
  (first + most recent 20 turns; older tool results truncated, except `read_file`
  results, which stay intact). Compaction *inside* a call is off by default — enable
  or tune it with `[project] history_max_turns` (0 = off), `history_keep_recent` and
  `history_tool_result_limit`/`history_tool_result_keep`; a single agent can override
  `history_max_turns` and cap its own tool calls (`tool_calls_limit`). Choose the within-call strategy with
  `history_compaction_strategy`: `lite` (window + clearing, default), `window`
  (drop old turns only), `clear` (truncate old results only), `summarize`
  (LLM summary of older turns, cached and refreshed every 10 ageing turns),
  `native` (provider-side compaction where the model supports it) or `off`.
  Prompt caching
  is enabled where the provider supports it. Event streams show throttled `progress`
  events during long steps, `tool_repeat` warnings when the same call repeats, and a
  `step_started` event (with the run's `current_step`) before every step.
- **Persistent queue**: submits queue per workspace (FIFO, no head-of-line blocking).
  Queued runs survive a service restart — they are re-enqueued at startup from their
  stored requests — while runs that were executing are marked `INTERRUPTED`. Queued
  runs can be edited, promoted or cancelled (dashboard queue panel, `dev-swarm queue`,
  or the MCP control server). With `pause_queue_on_failure`, a FAILED run pauses its
  workspace queue (committed artifacts stay, so the next run does not fail on them in a
  chain) until resumed via `POST /queue/resume`, `dev-swarm queue --server <url> --resume`
  or the dashboard Resume button (pauses are persisted in the store and survive restarts). `[project] on_failure` runs an argv hook on non-DONE
  runs before the queue advances (e.g. to park state for manual inspection).

[[steps]]
name = "lint"
uses = "command"               # or "agent.<name>" or "fail"
argv = ["ruff", "check", "."]
on_fail = "abort"              # or "retry_step" (+ retry_from = "<step>", retry = N)
# verify = true                # uncomment: this step passing counts as verification

[[steps]]
name = "test"
uses = "agent.tester"          # runs its own argv = ["pytest", "-q"]
argv = ["pytest", "-q"]
on_fail = "retry_step"
retry_from = "implement"

[done_when]                    # all true by default; waived criteria land in run warnings
plan = true
tests_passed = true
approved = true
committed = true
```

Check a file before using it (touches nothing):

```bash
dev-swarm validate-config pipeline.toml
```

The full default is in `dev_swarm/default_pipeline.toml`. Per-step `retry`
omitted = bounded by `--max-iterations`; `requires-python >= 3.11` (stdlib `tomllib`).

## Project config: `devswarm.toml` lives in the repo

A pipeline belongs to its project — put it at the repo root and it is picked
up automatically, no flags needed. Precedence, in order:
explicit `--config` flag > workspace `devswarm.toml` > built-in default.

```bash
# Scaffold a minimal setup in your repo (run inside it, or pass --dir),
# then edit the few lines you actually need to change
dev-swarm init
dev-swarm validate-config .devswarm

# This now uses the repo's .devswarm/pipeline.toml on its own
dev-swarm run --task "..." --dir /path/to/repo
```

The minimal scaffold is a single `.devswarm/pipeline.toml` (~25 lines):
the standard steps plus guidance comments. Steps referencing
`agent.planner`, `agent.coder`, `agent.tester`, `agent.reviewer`, or
`agent.integrator` use built-in defaults — add an `[[agents]]` block
only to override a role (model, tools, skills, MCP servers). Prefer the
old verbose scaffold (full pipeline copy + editable prompt files +
example skill)? `dev-swarm init --full`.

A service serves many projects at once: the pipeline is resolved per submit
from the target workspace and snapshotted for the run (mid-run edits don't
affect it). `serve --config file.toml` keeps its override meaning for all
submits. The run record shows which pipeline was used
(`explicit:…` / `project:…` / `default`), visible in the dashboard detail.

### Different model per step

Any agent step accepts `model`; precedence is step > agent > run:

```toml
[[steps]]
name = "review"
uses = "agent.reviewer"
model = "openai-codex:gpt-5.6-luna"   # strong model only where it matters
```

No model anywhere = heuristic fallback, as before.

### Custom OpenAI-compatible endpoints + `.env`

Any model starting with `custom:` (alias `openai-compat:`) is built on an
endpoint you configure — e.g. a local gateway, LM Studio, Ollama, or any
OpenAI-compatible API:

```toml
[[agents]]
name = "coder"
role = "coder"
model = "custom:muse-spark-1.3-contributor"
```

```bash
# .env (never commit it — keys travel with the project, real env always wins)
DEV_SWARM_API_BASE=https://host:port/v1
DEV_SWARM_API_KEY=your-key-here
# OPENCODE_GO_API_BASE / OPENCODE_GO_API_KEY work as fallbacks
# DEV_SWARM_API_WIRE=chat|responses   # default chat (auto: responses if base ends with /responses)
# DEV_SWARM_API_SESSION=abc123        # sent as x-opencode-session when the gateway needs it
```

Resolution order for env files: `--env-file` (if passed to `run`/`serve`) >
`<workspace>/.env` (auto-loaded per run, also by the service) > `./.env`.
A missing base URL with a `custom:` model fails fast with a clear
error instead of silently falling back. Technical note: custom endpoints use a
degradation ladder — structured output + native tools → prompted output + tools →
text + JSON parse — probed once per model and remembered for the process (per-agent
`native_tools = "auto"|"on"|"off"` forces or skips it). Gateways known to reject forced
tool choice (e.g. muse-ember) declare a model profile and skip the structured probe.
Native read/write/check tools work through the ladder; external MCP servers are still
skipped on custom endpoints (with a warning), since they need native tool calls. If a configured model call fails with a
provider/transient error (429/5xx/timeout/auth), the step fails with the original
error after retries instead of silently falling back to heuristics; heuristics are
used only when no model is configured, or when the gateway rejects the call as
incompatible (marked `fallback: true` on the step event and failed).

## Project directory: `.devswarm/`

When prompts grow long, move the project config into a directory:

```
my-repo/
  devswarm.toml                # still works on its own (dir wins if both exist)
  .devswarm/
    pipeline.toml              # same schema, plus file refs below
    agents/
      planner.md  coder.md  tester.md  reviewer.md  integrator.md
    skills/
      ponytail/SKILL.md        # skill packs, see below
```

Reference prompt files from the pipeline (paths relative to `.devswarm/`):

```toml
[[agents]]
name = "reviewer"
role = "reviewer"
system_prompt_file = "agents/reviewer.md"   # or inline system_prompt (not both)
```

`dev-swarm init --dir` scaffolds this layout (pipeline + 5 prompt files +
`skills/example`). `validate-config` accepts files or directories.

### Agent skills (e.g. ponytail on the coder)

```toml
[[agents]]
name = "coder"
role = "coder"
skills = ["ponytail"]
```

```bash
mkdir -p .devswarm/skills/ponytail
# write .devswarm/skills/ponytail/SKILL.md (same format as Claude Code / OpenCode skills)
```

The skill content is injected into the agent's system prompt at load time
(snapshot per run, like the pipeline). Missing `SKILL.md` fails validation.

### MCP servers

```toml
[mcp.servers.github]
command = "docker"
args = ["run", "-i", "--rm", "ghcr.io/github/github-mcp-server", "stdio"]
# url = "http://localhost:8000/mcp"   # alternative to command (HTTP transport)
# tools = ["list_issues"]             # omit to allow all server tools

[[agents]]
name = "coder"
role = "coder"
mcp = ["github"]
```

With a real model the agent calls these tools via pydantic-ai (`pip install
"pydantic-ai-slim[mcp]"` for live servers); without a model the step falls
back to heuristics and records a warning. `validate-config` never starts
servers. Trust note: a repo's MCP servers run its commands — `serve` over
untrusted checkouts trusts their servers like their code.

Programmatic use:

```python
from dev_swarm import run_task
from dev_swarm.config import load_pipeline
from dev_swarm.models import RunConfig

result = run_task("Fix the typo", "/path/to/repo", RunConfig(),
                  pipeline=load_pipeline("pipeline.toml"))
print(result.outcome, result.integration.branch)
```

## MCP control server (drive dev-swarm from an agent)

dev-swarm can expose itself as an MCP server so Claude Code, Codex, VS Code,
Emacs and other MCP clients can list projects, submit tasks, follow runs,
retry/cancel, read diffs, and see stats — with the same guardrails as the
HTTP service (workspace allowlist, busy lock, push/PR/worktree off unless
requested):

```bash
dev-swarm-mcp --db /tmp/swarm.db --allowed-root /home/you/projects
# equivalently: dev-swarm mcp --db /tmp/swarm.db --allowed-root /home/you/projects
# optional HTTP transport instead of stdio: add --transport http --host 127.0.0.1 --port 8766
```

Tools: `projects_list`, `project_runs`, `run_submit`, `run_status`,
`run_events`, `run_retry`, `run_cancel`, `run_diff`, `stats_summary`,
`queue_list`, `queue_update`, `queue_promote`, `memory_list`,
`memory_delete`, `run_approve`.
Resources: `devswarm://projects`, `devswarm://projects/{id}/runs`,
`devswarm://runs/{id}`, `devswarm://runs/{id}/events`.

Client snippets:

```bash
# Claude Code
claude mcp add dev-swarm -- dev-swarm-mcp --allowed-root /home/you/projects
```

```toml
# Codex (~/.codex/config.toml)
[mcp_servers.dev-swarm]
command = "dev-swarm-mcp"
args = ["--allowed-root", "/home/you/projects"]
```

```elisp
;; Emacs (mcp-hub): add to mcp-hub-servers
("dev-swarm" . (:command "dev-swarm-mcp"
                :args ("--allowed-root" "/home/you/projects")))
```

Trust model: over stdio the server is a local subprocess your client launches,
so it is exactly as trusted as the client. The optional HTTP transport has
no auth and therefore binds loopback only — the server refuses non-loopback
hosts; use stdio whenever a client can launch the process itself. Run one control
process per database: `serve` and `dev-swarm-mcp` each keep their own queue,
locks and approvals in memory, so pointing both at the same DB splits control
(startup warns when another live process already owns runs there).

## Safety

- All file/shell/git operations are bound to `--dir`; path escapes are rejected.
- Coder file writes are rejected anywhere inside `.git` (symlinks included),
  and existing test files are append-only (the reviewer rejects rewrites of
  tests and any change to test-runner config files).
- Commands run with cwd forced to the workspace + timeout; on timeout or
  cancel the whole process group is killed, not just the direct child.
- Commits land on `agent/<run-id>-<slug>`; push to `main`/`master` is refused
  and push is off unless `--push` is given.
- Secrets are redacted from traces/logs.

## Eval smoke tests

`tests/test_eval_smoke.py` drives the real pipeline end-to-end with a
scripted model (tool-reading coder, risk-gate ordering, memory recall)
— deterministic and offline. An opt-in live variant exercises the
configured model against a scratch repo:

```bash
DEV_SWARM_EVAL_LIVE=1 pytest tests/test_eval_smoke.py  # needs model credentials in env or DEV_SWARM_EVAL_ENV_FILE
```

## Layout

- `dev_swarm/models.py` — typed contracts
- `dev_swarm/workspace.py`, `tools_fs.py`, `tools_cmd.py`, `tools_git.py` — scoped tooling
- `dev_swarm/agents/` — planner/coder/tester/reviewer/integrator
- `dev_swarm/orchestrator.py` — pipeline interpreter: steps, retries, workspace lock
- `dev_swarm/config.py` — TOML pipeline/agents/project config loading
- `dev_swarm/api.py` — `run_task()` core entry
- `dev_swarm/executor.py` — background executor (thread pool, cancel, retry)
- `dev_swarm/store.py` — SQLite run/event store
- `dev_swarm/events.py` — typed event payloads
- `dev_swarm/projects.py`, `dev_swarm/stats.py`, `dev_swarm/memory.py` — project discovery, statistics, run-memory digest
- `dev_swarm/service.py` — HTTP API + SSE streams + dashboard backend
- `dev_swarm/mcp_server.py` — dev-swarm exposed as an MCP control server
- `dev_swarm/mcp.py`, `dev_swarm/llm.py` — external MCP toolsets; model construction (stock + custom endpoints)
- `dev_swarm/capability.py` — per-call agent capability: native toolset, per-role tool filter, history compaction, event stream
- `dev_swarm/dotenv.py`, `dev_swarm/observability.py` — per-run env scoping; spans, events, secret redaction
- `dev_swarm/cli.py` — CLI
