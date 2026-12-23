## Context

Memory entries live in the run store's `memory_entries` table, scoped
by resolved workspace path. Projects in the API are identified by the
stable hash id; resolving id->path reuses the existing project summary
assembly (scan cache + history), which the projects endpoint already does.

## Decisions

### 1. Endpoints resolve project id through the summaries assembly
- **Decision:** Shared `_find_project(app, store, roots, project_id)` used
  by memory routes; 404 when unknown. Delete is scoped by the resolved
  path so ids from another workspace cannot cross-delete.
- **Why:** One resolution path; scoping is structural.

### 2. Retention: newest 200 per workspace, pruned on insert
- **Decision:** After each insert, delete rows for that workspace beyond
  the newest 200.
- **Why:** Bounded growth without a background job; newest knowledge is
  also what search ranks first on ties.

### 3. Recall visibility via submit-time event
- **Decision:** Executor computes the recalled set for the submit task
  (same search the digest uses) and emits `memory_recalled` with count
  and ids when non-empty.
- **Why:** Auditable injection without changing the digest composition.

## Risks / Trade-offs

- [Summary assembly cost per memory request] -> Same cost class as
  GET /projects itself; acceptable for a local tool.

## Open Questions

- Semantic recall (embeddings) remains a follow-up; keyword ranking is
  the documented v1.
