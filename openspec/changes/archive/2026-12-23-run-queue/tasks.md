## 1. Executor scheduler

- [x] 1.1 Pending deque + condition scheduler (N workers, per-key eligibility, FIFO, no head-of-line blocking); submit creates QUEUED rows and enqueues instead of raising busy
- [x] 1.2 Worker flips QUEUED->RUNNING at start; `queue_snapshot()` with per-workspace positions; queued cancel removes + marks CANCELLED; shutdown interrupts pending

## 2. State handling everywhere

- [x] 2.1 QUEUED as non-terminal: stats, memory digest, prune (SQL+preview), event-stream termination, cancel paths, startup sweep
- [x] 2.2 `is_active` true only while executing; run payloads gain `queue_position`

## 3. Surfaces

- [x] 3.1 Service `GET /queue`, submit no longer 409s on busy
- [x] 3.2 Dashboard: QUEUED pill + position badge in runs/project lists, queue panel with per-entry cancel (live via SSE feed), queued banner + cancel on run detail
- [x] 3.2 MCP `queue_list` + queued-aware cancel; CLI `dev-swarm queue`

## 4. Verification

- [x] 4.1 Tests: same-workspace FIFO order (3 submits, sequential execution), cross-workspace not blocked by busy head, pool bound (workers=1 serializes), queued cancel + position advance, worktree runs not serialized, sweep marks dead QUEUED rows, stats/prune treat QUEUED as non-terminal
- [x] 4.2 Full suite green; smoke: submit 3 tasks to one repo via service, watch queue drain in order

## 5. Edit & promote queued runs

- [x] 5.1 `Executor.update_queued(run_id, **changes)` (validate like submit; workspace immutable; running/terminal rejected) + `promote_queued(run_id)` (head of same-key pending segment)
- [x] 5.2 Service `PATCH /runs/{id}` + `POST /runs/{id}/promote`; MCP `queue_update`/`queue_promote` tools
- [x] 5.3 Dashboard: Edit (prefilled form) and Promote actions on queued entries in the queue panel
- [x] 5.4 Tests: edit queued params takes effect at execution, edit running/terminal rejected, promote reorders within workspace only, positions recompute
