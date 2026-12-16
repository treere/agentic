## Context

`serve` exposes `POST /runs` taking an arbitrary `workspace_dir` — fine for
localhost CLI use, unacceptable once browsers on the LAN can reach it. The
dashboard (`index.html`, vanilla JS) currently only lists and inspects. The run
store (SQLite) holds result fields but not the original submit parameters, so
retry must re-collect them from the user or persist them.

## Goals / Non-Goals

**Goals:**
- Submit from the UI with the same options as the CLI; land on the live detail.
- One-click retry of any finished run with identical parameters.
- Inspect what the run changed without touching git locally (diff view).
- Allowlist enforced server-side (client-side filtering is UX only).

**Non-Goals:**
- Editing/approving/merging from the UI (still observe + launch only).
- Multi-file side-by-side diff rendering (unified diff + stat is enough for v1).
- Per-user/per-token scoping (single operator service; documented).

## Decisions

### 1. Allowlist as server startup config, enforced in the service layer
- **Decision:** `serve --allowed-root DIR` (repeatable); `create_app(allowed_roots=...)`; `POST /runs` resolves the workspace and requires it under a root, else 422. Empty roots = current behavior + loud startup warning.
- **Why:** Enforcement at the trust boundary (service), not in UI/CLI; keeps local single-user flow working while making LAN use explicit.
- **Alternatives:** Default-deny with no override — breaks existing CLI-against-server use; per-request token — auth we explicitly deferred.

### 2. Persist the submit request on the run row
- **Decision:** New nullable `request` TEXT column (JSON of the submit body); lightweight `migrate()` in the store (`PRAGMA table_info` check). Retry = read row → re-POST internally via executor with same params.
- **Why:** Retry must be exact; re-typing invites drift. Migration keeps existing DBs working.
- **Alternatives:** Reconstruct from result fields — lossy (verify commands, model, push flag aren't all in the result).

### 3. Diff from git, computed on demand, truncated
- **Decision:** `GET /runs/{id}/diff` runs `git diff <base>...<branch>` (base = merge-base with default branch, fallback first-parent) through the existing git tool layer; cap ~100KB total with `truncated: true`; response includes per-file stat.
- **Why:** No storage cost, always fresh, read-only; truncation bounds LAN transfer and DOM size.
- **Alternatives:** Store diff at integration time — stale if branch moves, extra write path.

### 4. No-build UI additions in the same file
- **Decision:** Submit section + diff section in `index.html` with `fetch`/`EventSource` as today; after submit, navigate to detail and attach the existing follow logic.
- **Why:** Same zero-toolchain constraint as the current UI.
- **Alternatives:** Separate pages/bundler — rejected for v1 scope.

## Risks / Trade-offs

- [Workspace picker UX] → Text field + server-side validation error display; no directory browser (browsers can't list server paths anyway).
- [Huge diffs] → Truncation + stat-first rendering; full patch behind "show more" still capped.
- [Retry storm on a busy workspace] → Retry reuses the normal submit path, so 409 still applies.
- [Concurrent schema migration] → `migrate()` runs once at store open with `IF NOT EXISTS`-style guards; single service process owns the DB.

## Migration Plan

Additive: store column + migrate, endpoint, UI sections, CLI flag. Rollback: omit `--allowed-root` (current behavior + warning). Existing DBs migrate silently on open.

## Open Questions

- Cap size for diffs (proposed 100KB) and max files rendered?
- Should retry be blocked while the same workspace is busy (currently 409 surfaces — keep or pre-check in UI)?
