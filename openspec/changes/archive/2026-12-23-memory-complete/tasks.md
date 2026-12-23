## 1. Store retention & deletion

- [x] 1.1 Prune to newest 200 per workspace on add; `delete_memory`/`clear_memory` workspace-scoped

## 2. Surfaces

- [x] 2.1 Service memory list/delete endpoints + middleware prefix fix; project memory card in dashboard with delete
- [x] 2.2 CLI `memory` command (list/--forget/--clear-all)
- [x] 2.3 MCP `memory_delete` tool; `memory_recalled` event at submit

## 3. Verification

- [x] 3.1 Tests: cap pruning, scoped delete/clear, endpoint 404/401 paths, CLI list/forget, recalled event emission
- [x] 3.2 Full suite green
