## Context

Discovery today: explicit path > `.devswarm/pipeline.toml` >
`devswarm.toml` > built-in. The Executor resolves per submit (or uses
the server-level pipeline when `--config` was given to `serve`). Named
pipelines insert one more explicit choice between the server override
and default discovery.

## Goals / Non-Goals

**Goals:** per-workflow pipeline files selectable by name from every
surface; retry-safe; clear errors for unknown names.

**Non-Goals:** a pipeline registry/index file; merging pipelines;
selecting by name in `validate-config` (path form already works).

## Decisions

### 1. Canonical locations, first hit wins
- **Decision:** Search `.devswarm/pipelines/<name>.toml`, then
  `<name>.pipeline.toml` at the workspace root. Error lists both paths.
- **Why:** `.devswarm/pipelines/` keeps the project dir tidy; the root
  fallback serves repos that do not use `.devswarm/` at all.

### 2. Name is a validated slug, never a path
- **Decision:** `pipeline_name` must match `^[A-Za-z0-9_-]+$`; anything
  else (separators, dots, empty) is rejected at the API/config layer
  before any filesystem access beyond the two candidate locations.
- **Why:** Prevents traversal (`../etc`) through a submit field while
  keeping names shell-friendly (`bugfix`, `review-only`, `release_v2`).

### 3. Precedence: explicit config > named > discovery
- **Decision:** In Executor resolution: passed pipeline > server
  pipeline > named (from RunConfig) > default discovery. `run_task`
  mirrors it with its `pipeline`/`pipeline_name` params.
- **Why:** The server operator's `--config` override is a deployment
  decision and must keep winning; a submitter's explicit name beats
  ambient discovery.

### 4. Source label `named:<path>`
- **Decision:** Resolution returns source `named:<absolute path>`,
  shown in run records/dashboard like `project:`/`explicit:`.
- **Why:** Post-mortems must show which workflow file actually ran.

## Risks / Trade-offs

- [Name resolves to a different file after repo edits between submit
  and retry] -> Same class as project-config drift today; source label
  makes it visible. Snapshot-by-content is a possible follow-up.

## Open Questions

- Should `init` scaffold an empty `.devswarm/pipelines/` example?
  Lean: no — minimal setup stays minimal; docs mention the directory.
