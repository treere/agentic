## Why

dev-swarm can be driven from a browser, the CLI, or Emacs — but not from the
agents developers already live in (Claude Code, Codex, VS Code, Emacs MCP
clients). Exposing dev-swarm itself as an MCP server lets those clients list
projects, submit tasks, follow runs, retry/cancel, and inspect diffs through
the same protocol they already speak, reusing the exact executor, allowlist,
and safety policies of the HTTP service.

## What Changes

- New MCP server surface (`dev_swarm/mcp_server.py`, FastMCP from the official
  `mcp` SDK) wrapping the existing Executor/store: project discovery,
  project-scoped run listing, task submission, run status/events, retry,
  cancel, branch diff, and aggregate stats.
- Same guardrails as the HTTP service: `--allowed-root` workspace allowlist,
  git-repo validation, per-workspace busy lock, push/PR/worktree options
  defaulting off, diff truncation, secret-safe event payloads.
- Launch paths: `dev-swarm mcp` CLI command (stdio by default, optional
  streamable HTTP) plus a `dev-swarm-mcp` console script for one-line client
  configuration (Claude Code/Codex/Emacs).
- MCP resources for projects and runs (`devswarm://projects`,
  `devswarm://projects/{id}/runs`, `devswarm://runs/{id}`,
  `devswarm://runs/{id}/events`) alongside the tools.
- Small shared refactors so HTTP and MCP use one validation/discovery/stats
  implementation instead of two (workspace validation, project summaries,
  stats aggregation extracted from the CLI).

## Capabilities

### New Capabilities
- `control-mcp-server`: dev-swarm exposed as an MCP server — typed control tools and read resources over existing projects/runs, with service-identical safety semantics.

### Modified Capabilities
- `task-interface`: New `mcp` CLI subcommand and `dev-swarm-mcp` entrypoint to launch the control server (transport/db/roots/config options).

## Impact

- New dependency: official `mcp` Python SDK (FastMCP) for the server; imported lazily by the CLI so non-MCP use is unaffected if it is unavailable.
- Code: new `mcp_server.py` (+ thin tool handlers over Executor/store), extraction of shared helpers from `service.py`/`cli.py` (no behavior change to HTTP/CLI paths).
- Security: the MCP process is a local privileged client (submits work, pushes when asked) — stdio default keeps it launcher-scoped; HTTP transport requires the same care as `serve` on a LAN and is documented as such.
