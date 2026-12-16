## Context

Today the UI has two routes (`#/` global runs, `#/runs/<id>` detail) and the
submit modal asks for a free-text workspace path. The service already knows
everything needed to be project-aware: runs carry `workspace_dir`, the store
can filter by it (`list_runs_filtered`, used by CLI `history`), and `--allowed-root`
bounds which paths may be submitted to. The missing pieces are a project
discovery read-model and project-scoped navigation/submit in the frontend.

## Goals / Non-Goals

**Goals:**
- Open a project → see only its runs (live), its config source, its last outcome.
- Create a task *inside* that project with one click — workspace prefilled and locked, no path typing.
- Linkable project URLs; run detail links back to its project.
- Zero new storage, zero new write paths; discovery is read-only.

**Non-Goals:**
- A project registry CRUD (rename/pin/archive projects) — discovery is automatic.
- Editing `devswarm` config from the UI (files stay the source of truth).
- Multi-root tenancy/permissions (single operator, allowlist as today).
- Project-level settings beyond what config files already declare.

## Decisions

### 1. Project identity = hash of absolute path, discovery = scan + history
- **Decision:** `id = sha1(abs_path)[:12]`. `GET /projects` merges (a) git repos found by scanning each allowed root to depth 2 (dirs containing `.git`), and (b) distinct `workspace_dir` values from run history. History projects not under current roots are included but flagged `in_allowlist=false` (visible, submits to them still 422-guarded).
- **Why:** Scan covers brand-new projects (the bootstrap case: create the first task in a fresh repo); history covers everything actually run. Hash id is stable, URL-safe, and needs no table.
- **Alternatives:** Registry table with CRUD — state to maintain for data we can derive; name-as-id — collisions across roots.

### 2. Bounded, lazy scan (no background watcher)
- **Decision:** Scan on `GET /projects` request (depth ≤2 under each root, skip hidden/vendor dirs, cap results), cached in-process for ~30s. No daemon, no filesystem watcher.
- **Why:** The projects view is opened occasionally; a bounded scan of a few roots is milliseconds-to-decent and keeps the service stateless here. Cache kills repeat-open cost.
- **Alternatives:** Watchdog + index — new dep and lifecycle for a read model used by humans clicking around.

### 3. `GET /runs?workspace=<abs-path>` reuses everything
- **Decision:** Add optional `workspace` query param to the existing list (backed by `list_runs_filtered`); the SSE feed gains the same optional filter so the project view gets live updates with zero polling semantics change.
- **Why:** One list implementation, two scopes (global/project); the feed's change-detection hash naturally scopes per filter.
- **Alternatives:** `/projects/{id}/runs` subresource — duplicates list/feed logic for a rename.

### 4. Navigation: top-level tabs + project route, modal inherits context
- **Decision:** Top bar gains `Projects | Runs` tabs. Routes: `#/projects`, `#/projects/<id>`, `#/runs/<id>` (unchanged), `#/` = all runs (unchanged). The submit modal takes an optional project context: from a project view the workspace field is shown as a locked chip; from global views it shows a picker (known projects) + custom path textbox.
- **Why:** Matches the mental model (work inside a project; global list as firehose); deep links survive sharing; existing URLs keep working.
- **Alternatives:** Project as a filter chip on the global list only — cheaper, but no project identity/header/context for submit, which is the point.

### 5. Project summary is computed, not stored
- **Decision:** Each project summary is assembled on read: `name` (basename), `path`, `has_config` + `config_source` (dir/file/none via the same discovery rules as `resolve_pipeline`), `runs` count, `last_outcome`, `last_at`, `active` (any RUNNING). History-derived-only projects degrade gracefully (config check = filesystem probe at read time).
- **Why:** Always fresh (config added later shows up), nothing to migrate or sync.
- **Alternatives:** Persist summaries at submit — stale the moment someone edits config by hand.

### 6. Fallback when no roots are configured: history-only discovery
- **Decision:** Without `--allowed-root`, `GET /projects` returns history-derived projects only (the service already logs a loud warning for that mode).
- **Why:** Scanning arbitrary filesystem without a configured scope is a footgun; history is what the operator actually ran.
- **Alternatives:** Scan CWD — surprising scope, surprising results.

## Risks / Trade-offs

- [Scan cost on huge roots] → Depth cap + result cap + 30s cache; roots are operator-chosen.
- [Same repo reachable via two roots/paths (symlinks)] → Resolve absolute paths before hashing (existing `Workspace` behavior); residual dupes are cosmetic.
- [Stale project after repo moved/deleted] → History projects whose path no longer exists show `missing=true`; submits to them fail as today (422).
- [Feed filter mismatch] → Project view subscribes with `?workspace=`; global feed stays unfiltered; both share the change-hash machinery.

## Migration Plan

Additive: new endpoint + query param, new frontend views/routes; existing URLs/flows untouched. Rollback: previous UI (git). No DB migration.

## Open Questions

- Pin/favorite projects at the top? (Proposed: no for v1; sort by last activity.)
- Show active branch of each project on its card (cheap `git rev-parse` at scan time)? Proposed yes if trivial during scan, else defer.
