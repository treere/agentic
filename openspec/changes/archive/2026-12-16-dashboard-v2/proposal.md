## Why

The dashboard works but looks and feels like a debug page: one unstyled table,
a `<details>` form, `alert()`/`confirm()` popups, no hierarchy, no visual
language for run states. Since the UI is becoming the primary way to drive the
swarm (submit, watch, retry, cancel, inspect diffs), it needs to look
trustworthy and make the right action obvious — without adding a build step or
JS dependencies, which were deliberate constraints.

## What Changes

- A real app shell: top bar (brand, live connection status, New run button),
  runs view, run detail view — with a dark-first theme, outcome color tokens,
  and responsive layout (table collapses to cards on narrow screens).
- Runs view: search box, status filter chips (All/Running/Done/Failed/Cancelled),
  relative times ("3m ago"), durations, branch with copy button.
- Run detail: breadcrumb back, header card (task, status pill, duration,
  workspace, pipeline source, branch/commit + copy), visual phase stepper
  (done/current/failed), and tabs: Overview (plan/test/review/integration
  verdict cards + warnings), Events (live tail, autoscroll toggle, kind
  filter), Diff (file list + unified patch + copy, truncation notice).
- Submit becomes a modal dialog (native `<dialog>`) with inline validation and
  server errors; retry/cancel become two-step inline buttons (no `alert()`).
- Toasts for feedback, empty states ("No runs yet"), dark/light toggle
  persisted in localStorage, basic accessibility (labels, focus states,
  `aria-live` on the event stream).
- Tech: split the single file into `index.html` + `styles.css` + `app.js`
  (still zero dependencies, zero build), served as static files by the service.

## Capabilities

### New Capabilities
<!-- none: redesign of existing UI -->

### Modified Capabilities
- `web-ui`: App shell, theme, runs view (search/filter/times), detail (stepper, tabs, header card), toasts, empty states, dark/light mode, static split files.
- `ui-submit`: Submit moves into a modal with validation; retry/cancel become inline two-step actions with toast feedback.
- `ui-diff`: Diff viewer becomes a tab with file list, copy buttons, and truncation handling.

## Impact

- Frontend-only: no API changes; service only gains static file serving for the split assets (same `ui/` package dir).
- Existing bookmarks (`/` URL) keep working; SSE and endpoints untouched.
- `index.html` grows into three files — update packaging (already `ui/*`) and the UI hook tests.
