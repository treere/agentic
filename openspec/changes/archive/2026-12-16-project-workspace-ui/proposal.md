## Why

The dashboard is run-centric: one global list, and every submit starts by
typing a workspace path from memory. In practice you work *on a project* —
you want to open tetris2, see only its runs, and fire a new task at it without
retyping (or mistyping) its path. Making the project the unit of navigation
turns the UI from a generic log viewer into a workspace you live in.

## What Changes

- A **Projects** view: cards/list of known projects (path, name, config
  presence, run count, last outcome/time, active-run badge), deep-linkable.
- A **Project view**: header (path, config source, copy path), its runs only
  (live, same table/filters), and a primary **New task** action that opens the
  submit modal with the workspace prefilled and locked to this project.
- The submit modal gains a project picker (dropdown of known projects) when
  opened globally; free-text path stays as the custom option.
- New `GET /projects` endpoint merging two sources: git repositories found by
  scanning the configured `--allowed-root` directories, and distinct
  workspaces already present in run history. Each project carries a stable id
  (hash of absolute path) used in URLs; `GET /runs` gains a `?workspace=`
  filter so the project view reuses the existing live feed.
- Run detail back-link points to its project when known; the global Runs view
  stays as the "everything" stream.

## Capabilities

### New Capabilities
- `project-workspace-ui`: Projects list + project view (its runs, context actions), project-scoped submit, project picker in the modal.

### Modified Capabilities
- `service-api`: New `GET /projects` (scan + history merge, stable ids, config/run summaries); `GET /runs` accepts a `workspace` filter.
- `web-ui`: Top-level navigation (Projects / All runs), project view routing (`#/projects/<id>`), back-links from run detail to its project.
- `ui-submit`: Submit modal supports a project context (prefilled/locked workspace) and a project picker when opened globally.

## Impact

- Backend: one read-only discovery endpoint (bounded filesystem scan under the already-configured allowed roots, depth-limited, no writes); no schema changes (run summaries reuse existing store queries).
- Frontend: two new views + modal context; existing flows (list, detail, retry, cancel, diff, SSE feed) unchanged underneath.
- Security posture unchanged: discovery only enumerates what the allowlist already permits submitting to; with no `--allowed-root` configured, discovery falls back to history-derived projects only.
