## 1. Shared helpers (refactor, no behavior change)

- [x] 1.1 Extract workspace validation (exists/git/allowlist) from the HTTP service into a shared helper used by both transports
- [x] 1.2 Extract project discovery/summary assembly and stats aggregation into shared helpers used by HTTP, CLI, and MCP

## 2. MCP server surface

- [x] 2.1 Add `dev_swarm/mcp_server.py` with FastMCP tools: projects_list, project_runs, run_submit, run_status, run_events, run_retry, run_cancel, run_diff, stats_summary (read-only annotation where applicable; lazy SDK import)
- [x] 2.2 Add MCP resources for projects, project runs, run record, and run events mirroring the tool reads
- [x] 2.3 Wire tool errors to the service's validation/busy messages; submit defaults keep push/PR/worktree off unless requested

## 3. Launch & docs

- [x] 3.1 Add `dev-swarm mcp` subcommand and `dev-swarm-mcp` console script (db/roots/config/transport flags); declare the `mcp` dependency
- [x] 3.2 Document client configuration snippets (Claude Code, Codex, Emacs) and the trust model (stdio local subprocess; HTTP transport caution) in README

## 4. Verification

- [x] 4.1 Add automated tests: tool handlers against a temp store/repo (submit→status→events→done with a heuristic pipeline, retry, cancel, diff, unknown/busy/outside-roots errors), resources mirror reads, in-process MCP client round-trip, CLI launch flags parse (no live server left running)
- [x] 4.2 Run the full suite (HTTP/CLI behavior unchanged by the extractions)
