## Context

The service API is stable and transport-agnostic (JSON over HTTP). Emacs can
consume it with built-in `url.el` (async `url-retrieve`) and render with
`tabulated-list-mode` / `diff-mode` / `special-mode`. No python or server work
is needed — this change is a pure client, like the browser dashboard but for
the editor.

## Goals / Non-Goals

**Goals:**
- Submit, follow, inspect, retry, cancel — the full loop — without leaving Emacs.
- Zero dependencies: Emacs 27+ built-ins only (`url`, `json`, `tabulated-list`, `diff-mode`, `project`).
- Async everywhere (never block the editor on HTTP).

**Non-Goals:**
- MELPA packaging / distribution (single file to load; packaging later).
- Streaming SSE in Emacs (timer polling every few seconds; simpler and robust).
- Editing pipeline config from Emacs (submit only; config lives in files).
- Magit buffer integration (detail buffer links branch names as text; deep magit wiring deferred).

## Decisions

### 1. One file, built-ins only
- **Decision:** `editors/emacs/dev-swarm.el`, `require` only built-ins; `defcustom dev-swarm-server` for the base URL.
- **Why:** `load-file` and go — no package manager dance on servers; easy to vendor.
- **Alternatives:** MELPA package with `request.el` dep — nicer HTTP, but a hard dep for cosmetic gain.

### 2. Polling, not SSE, for follow mode
- **Decision:** `run-at-timer` polling `GET /runs/{id}` (+ events endpoint optional later); auto-cancel timer on terminal outcome.
- **Why:** `url.el` + SSE framing by hand is brittle; 2–3s polling is plenty for phase-level updates and survives network hiccups.
- **Alternatives:** Hand-rolled SSE over `url-retrieve` chunk filters — fragile, gains little.

### 3. tabulated-list for the runs buffer, special-mode for detail
- **Decision:** `dev-swarm-list-mode` derives from `tabulated-list-mode` (id, task, outcome, phase, age columns; `g` refreshes; RET opens detail). Detail is a `special-mode` buffer with sections + buttons (`widget` links or plain `RET`-able text buttons).
- **Why:** Native Emacs UX conventions (same keys as `list-packages`, `magit`-ish section jumps); zero widget toolkit to learn.
- **Alternatives:** `magit-section` — nicer but an external dep, violating decision 1.

### 4. Diff via diff-mode on the unified patch
- **Decision:** `Show diff` button fetches `/diff` and renders the patch in a `*dev-swarm diff*` buffer with `diff-mode` (navigation, refine, `C-c C-a` apply if the user wants).
- **Why:** diff-mode is the editor's native patch UI — free hunk navigation and apply.
- **Alternatives:** Custom rendering — worse than built-in, always.

### 5. Workspace defaults to current project
- **Decision:** Submit defaults directory to `projectile`/`project.el` root, else `default-directory`; task prefilled from active region text when present.
- **Why:** The common case (build what I'm editing) is two keystrokes; region-prefill turns a selected TODO into a task.
- **Alternatives:** Always prompt bare — slower, no smarter.

### 6. Feedback via Echo area + optional desktop notification
- **Decision:** `message` on transitions; `notifications-notify` when available (guarded by `fboundp`) on terminal outcome.
- **Why:** Works headless/terminal and on desktop without deps.

## Risks / Trade-offs

- [Async url.el error handling] → Central `dev-swarm--request` wrapper normalizes HTTP/network errors into user messages; 4xx bodies shown, not dumped.
- [Timers leak on killed buffers] → Timer stored buffer-locally, cancelled on kill via `kill-buffer-hook`.
- [Byte-compile warnings on older Emacsen] → Target 27.1 built-ins (`project.el` guarded: fall back to `default-directory` when absent).
- [Auth] → None, same as the dashboard (localhost/trusted LAN assumption documented in header).

## Migration Plan

Additive single file + docs. Rollback: delete the file. No server, spec, or test-suite changes (Emacs tested separately — see tasks).

## Open Questions

- Keybindings: propose a `dev-swarm-` prefix map but leave global keys to the user (document suggested `C-c s` bindings)? Proposed yes.
- Should follow-mode also tail the event stream endpoint, or is status polling enough for v1? Proposed: status polling v1, events later.
