## 1. Projects discovery (backend)

- [x] 1.1 Implement `GET /projects`: bounded scan (depth ≤2) of allowed roots for `.git` dirs merged with distinct history workspaces; stable path-hash ids, config presence/source, run count, last outcome/time, active flag, missing flag; short in-process cache
- [x] 1.2 Add optional `workspace` filter to `GET /runs` and the `/runs/events` feed (reuse store filtering + change-hash scoping)
- [x] 1.3 Fall back to history-only discovery when no `--allowed-root` is configured

## 2. Project views (frontend)

- [x] 2.1 Top-bar Projects/Runs tabs + hash routes (`#/projects`, `#/projects/<id>`); Projects view cards sorted by last activity (zero-run repos included)
- [x] 2.2 Project view: header (path + copy, config source), its runs only via filtered feed, live updates, New task scoped to the project
- [x] 2.3 Run detail: workspace links to its project view; breadcrumb returns to the project when known

## 3. Scoped submit

- [x] 3.1 Submit modal accepts a project context (workspace prefilled + locked chip) and, from global views, a project picker + custom path option
- [x] 3.2 Post-submit navigates to the new run detail (unchanged flow); server errors stay inline

## 4. Verification

- [x] 4.1 Add automated tests: discovery merge (scan finds zero-run repo, history-only project flagged, stable ids), workspace filter on list+feed, project view hooks, scoped submit prefill, detail back-link
- [x] 4.2 Update README (Projects view tour, discovery sources, allowlist interplay)
