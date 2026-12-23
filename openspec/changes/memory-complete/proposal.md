## Why

The memory layer exists (store, remember tool, budgeted recall into
prompts) but is invisible and unmanaged: no UI view, no CLI, no
deletion path, and no bound on growth per workspace. Operators cannot
see what agents remember, correct it, or clean it up.

## What Changes

- Service endpoints: `GET /projects/{id}/memory` (newest-first entries)
  and `DELETE /projects/{id}/memory/{entry_id}` (workspace-scoped delete),
  both behind the existing token middleware.
- Dashboard: a Memory card in the project view listing entries (content,
  tags, date, source run) with per-entry delete.
- CLI: `dev-swarm memory [--dir .] [--forget ID | --clear-all]` against
  a `--db` store, for terminal-first operators.
- Retention cap: at most 200 entries per workspace (oldest pruned on add).
- Visibility: submit emits `memory_recalled {count, entry_ids}` when
  recalled entries were injected, so history shows what the run knew.

## Capabilities

### Modified Capabilities
- `service-api`: project memory list/delete endpoints; token gate covers `/projects/*`.
- `task-interface`: `memory` CLI subcommand.
- `control-mcp-server`: `memory_delete` tool.

## Impact

- Code: `store.py` (prune-on-add, delete/clear), `service.py` (routes,
  middleware prefix), `executor.py` (memory_recalled event),
  `cli_history.py` + `cli.py` (command), `ui/app.js` (project memory card),
  `mcp_server.py` (delete tool).
- Behavior: memory writes capped per workspace; nothing else changes.
