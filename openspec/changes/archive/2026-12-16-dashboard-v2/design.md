## Context

`dev_swarm/ui/index.html` is one 140-line file: table + detail div + inline
script, default browser styling, `alert()`/`confirm()` for feedback. It covers
the flows (list, detail, submit, retry, cancel, diff, SSE) but has no visual
hierarchy: states are text, actions are scattered buttons, errors vanish into
popups. The redesign keeps every flow and constraint (no build, no JS deps,
same API) and adds the missing design layer: layout, tokens, states, feedback.

## Goals / Non-Goals

**Goals:**
- A dashboard that looks intentional: consistent tokens, readable states at a
  glance, obvious primary action per view.
- Same flows, better UX: submit modal, tabbed detail, live events with control
  (pause/filter), diff you can scan and copy from.
- Accessible and responsive baseline, not an afterthought.
- Still three static files, no toolchain, served by the existing service.

**Non-Goals:**
- New backend endpoints (pure frontend + static serving).
- Charts/graphs of run history (tables + pills suffice).
- Design system docs or component library (tokens in `:root`, documented in CSS comments).
- Per-user theming beyond a persisted dark/light toggle.

## Decisions

### 1. Dark-first theme with CSS custom properties
- **Decision:** `:root` tokens (`--bg`, `--surface`, `--text`, `--accent`, outcome colors, mono stack); `data-theme="light"` override; toggle persisted in `localStorage`, default from `prefers-color-scheme`.
- **Why:** The UI is watched for minutes during runs — dark-first suits that; tokens make the two themes one-line-apart and keep contrast tunable in one place.
- **Alternatives:** Single dark theme — alienates light-mode users for zero saved complexity; full theming UI — overkill.

### 2. Split into `index.html` + `styles.css` + `app.js`, served statically
- **Decision:** Three files under `dev_swarm/ui/`; service mounts them (explicit routes or `StaticFiles` — stdlib-fastapi, no new dep). `index.html` keeps semantic skeleton; all behavior in `app.js`.
- **Why:** A 140-line file becomes ~600 lines; splitting is what keeps it maintainable without a bundler. Packaging already includes `ui/*`.
- **Alternatives:** Keep one file — becomes uneditable; introduce Vite — violates the no-build constraint for marginal gain.

### 3. App shell: top bar + two views, no router library
- **Decision:** Top bar (brand, connection dot, New run button) + view switching by hash (`#/` runs, `#/runs/<id>` detail) with `hashchange` listener.
- **Why:** Deep-linkable runs (shareable URLs) with ~10 lines of code; no dependency.
- **Alternatives:** Single scrolling page — loses linkability; hash router lib — unnecessary.

### 4. Phase stepper derived from `phase_history`
- **Decision:** Canonical order plan→implement→test→review→integrate(+done/failed/cancelled terminal); each step dot is done (visited), current (last of history while RUNNING), failed (terminal FAILED on that phase), or todo. Unknown custom phases render as generic dots in visit order.
- **Why:** Honest visualization that degrades gracefully for custom pipelines instead of hardcoding five steps.
- **Alternatives:** Five hardcoded dots — breaks on custom pipelines (which we explicitly support).

### 5. Tabs with an Events tab you can control
- **Decision:** Overview / Events / Diff tabs. Events: autoscroll toggle (default on, pauses on manual scroll), kind filter chips, `aria-live="polite"`, capped DOM nodes (e.g. last 500) for long runs.
- **Why:** The event stream is the "watch it work" core; long runs would otherwise jank the DOM and annoy.
- **Alternatives:** Single scrolling detail — unusable past a few dozen events.

### 6. Native `<dialog>` + two-step destructive buttons + toasts
- **Decision:** Submit in a native modal (Esc/backdrop close, focus trap-ish via autofocus); retry/cancel arm-then-confirm inline ("Cancel?" → "Sure?"); all feedback as toasts, never `alert()`.
- **Why:** Native dialog is accessible and dependency-free; two-step inline confirm keeps context (no modal-on-modal).
- **Alternatives:** Custom modal div — reimplements focus/esc handling badly.

### 7. Relative times, durations, copy buttons, empty states
- **Decision:** `timeago` rendering refreshed on a timer; duration from created/finished; copy buttons for run id/branch/diff hunks; friendly empty states per view.
- **Why:** Small details that make a tool feel finished; each is a few lines.
- **Alternatives:** Raw ISO timestamps — precise but unreadable at a glance. (Full timestamp stays in `title` tooltips.)

## Risks / Trade-offs

- [Hash routing vs future server routes] → `#`-based, never collides with API paths.
- [CSS growth without tooling] → Single `styles.css` with token + component comments; ~400 lines is fine unbundled.
- [DOM churn on fast event streams] → Cap rendered events + `requestAnimationFrame`-batched appends if needed (measure first).
- [Contrast in both themes] → Pick tokens against WCAG AA for text; verify by reading, not tooling.

## Migration Plan

Pure replacement of `ui/` contents + static serving in `service.py`; API untouched. Rollback: previous single `index.html` (git). Tests updated to new hooks (ids/classes), not removed. Order: static serving → shell/theme → runs view → detail/stepper/tabs → submit modal/actions → polish (toasts, times, copy).

## Open Questions

- Should the top bar show server identity (host/db path) to distinguish tabs pointing at different services? Proposed yes, cheap (`GET /` can't tell — add tiny `GET /meta`? That IS a new endpoint; defer unless wanted).
- Monospace stack preference: ui-monospace stack vs bundled font? System stack, no downloads.
