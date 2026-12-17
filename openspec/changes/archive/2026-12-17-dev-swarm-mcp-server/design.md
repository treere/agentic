## Context

dev-swarm already consumes external MCP servers (`dev_swarm/mcp.py`,
`mcp-servers` capability, attached to agents as toolsets). The inverse —
being an MCP server other agents drive — does not exist: today the only
programmatic surfaces are the HTTP API and the Python library. The official
Python MCP SDK ships FastMCP (`mcp.server.fastmcp.FastMCP`), the standard way
to expose tools/resources, with stdio and streamable-HTTP transports.

## Goals / Non-Goals

**Goals:**
- Any MCP client can list projects, submit tasks, follow, retry, cancel, and inspect diffs of dev-swarm runs.
- One implementation of validation/discovery/stats shared with HTTP/CLI (no divergent semantics).
- Zero extra moving parts for the common case: stdio subprocess launched by the client.

**Non-Goals:**
- Replacing the HTTP service/UI (MCP is an additional transport over the same core).
- MCP prompts, sampling, or elicitation (tools+resources only in v1).
- Multi-user auth on the HTTP transport (documented LAN/localhost trust, same as `serve`).

## Decisions

### 1. FastMCP (official `mcp` SDK), stdio-first
- **Decision:** Implement with `FastMCP` from the `mcp` package; default transport stdio, `--transport http` runs streamable HTTP on host/port flags. Import lazily inside `mcp_server.py` so the rest of dev-swarm works without it.
- **Why:** This is the reference SDK clients expect; stdio matches how Claude Code/Codex/VS Code launch local MCP servers. Lazy import keeps the (already heavy) agent stack untouched when MCP-server mode is unused.
- **Alternatives:** Hand-rolled JSON-RPC over stdio — reinventing framing/negotiation; pydantic-ai agent-as-server — designed for agents, not arbitrary tool surfaces.

### 2. Thin tools over Executor + store, shared helpers extracted
- **Decision:** Tool handlers call the existing `Executor` (submit/cancel/resubmit) and `RunStore` queries. Extract from `service.py`/`cli.py` into shared helpers: workspace validation (exists/git/allowlist), project summary/discovery assembly, and stats aggregation — HTTP and MCP both call them.
- **Why:** Identical error semantics (busy → tool error, outside allowlist → rejected) with one code path; the refactor is mechanical and covered by existing tests.
- **Alternatives:** Duplicate logic in MCP handlers — guaranteed drift on the safety-critical paths.

### 3. Tool surface mirrors the HTTP API, read/write annotated
- **Decision:** Tools: `projects_list`, `project_runs` (by project id or workspace), `run_submit` (task/workspace plus max_iterations, max_tokens, model, allow_push, open_pr, worktree, base_branch — all defaulting to today’s safe defaults), `run_status`, `run_events` (tail with limit), `run_retry`, `run_cancel`, `run_diff` (capped), `stats_summary`. Read-only tools carry `readOnlyHint`; cancel/retry/submit do not. Resources mirror the main reads.
- **Why:** Clients can render confirmations correctly; parameter parity with the API prevents a second, divergent submit contract.
- **Alternatives:** Minimal read-only v1 — safer first step, but the requested value is *control* (submit/cancel), and Executor already enforces the guardrails.

### 4. Launch: `dev-swarm mcp` and dedicated `dev-swarm-mcp` script
- **Decision:** `dev-swarm mcp [--db][--allowed-root]...[--config][--transport stdio|http][--host][--port]` plus console script `dev-swarm-mcp` with the same flags, suitable for one-line client configs (`command: dev-swarm-mcp, args: [--allowed-root, /path]`). Docs include Claude Code (`claude mcp add`), Codex (`config.toml` mcp_servers) and Emacs (`mcp-server` snippets.
- **Why:** Two one-liners cover both operator-launch and client-launch styles; flags map 1:1 to the HTTP service’s trust knobs.
- **Alternatives:** HTTP-only — forces users to run and babysit a daemon for what is usually a per-session subprocess.

### 5. Errors as tool errors with the service’s messages
- **Decision:** Validation/busy/unknown-id failures return MCP tool errors carrying the same human-readable messages the HTTP layer produces (invalid workspace, outside allowed roots, workspace busy, unknown run); no partial submits.
- **Why:** Consistent mental model across transports; clients surface the message verbatim.
- **Alternatives:** Silent clamping (e.g. downgrade worktree when unsupported) — hides misconfiguration, the exact behavior the project validators elsewhere reject.

## Risks / Trade-offs

- [Two processes (HTTP serve + MCP) sharing one SQLite DB] → SQLite WAL-ish tolerance via per-call connections is already the store’s model (busy timeout 30s); documented that concurrent writers are owner responsibility.
- [`mcp` SDK churn] → Thin surface (decorators + run), pinned lower bound; handlers are plain functions testable without the protocol.
- [MCP client auto-invoking submit] → Same as any agent tool: operator configures the client; allowlist + defaults-off push/PR remain the guardrails.

## Migration Plan

Additive: new module, console script, CLI subcommand, helper extractions. No endpoint/config changes; HTTP service behavior identical. Rollback: stop launching the MCP server (remove client config).

## Open Questions

- Should `run_submit` expose `model` given the UI deliberately dropped it? Current lean: yes (API/CLI parity for programmatic clients), defaults still come from project config.
- HTTP transport auth token env (`DEV_SWARM_MCP_TOKEN`)? Deferred unless MCP-over-HTTP is used beyond localhost.
