## 1. Shell & static serving

- [x] 1.1 Serve `index.html` + `styles.css` + `app.js` from `dev_swarm/ui/` (explicit static routes, correct content types)
- [x] 1.2 Build the app shell: top bar (brand, connection status, New run), hash routing (`#/` runs, `#/runs/<id>`), dark-first theme tokens + light toggle

## 2. Runs view

- [x] 2.1 Search box + status filter chips + relative times + durations + branch copy button + empty state
- [x] 2.2 Keep live updates (SSE/poll) working with filters applied

## 3. Run detail

- [x] 3.1 Header card (task, status pill, duration, workspace, pipeline source, branch/commit + copy) + breadcrumb + actions
- [x] 3.2 Phase stepper derived from phase history (done/current/failed/todo, tolerant of custom phases)
- [x] 3.3 Overview tab: plan/test/review verdict cards + warnings + integration summary
- [x] 3.4 Events tab: live tail with autoscroll toggle, kind filter, DOM cap, aria-live
- [x] 3.5 Diff tab: file list with stats, unified patch, copy buttons, truncation notice

## 4. Actions & feedback

- [x] 4.1 Submit modal (native dialog, validation, inline server errors) navigating to live detail
- [x] 4.2 Two-step inline retry/cancel (no popups) + toast feedback system
- [x] 4.3 Dark/light toggle persisted; responsive collapse; focus states

## 5. Verification

- [x] 5.1 Update automated UI tests to new hooks (shell, views, modal, tabs, stepper, toasts); assert static assets served
- [x] 5.2 Refresh README UI section (views, shortcuts, theme) — no screenshots, concise tour
