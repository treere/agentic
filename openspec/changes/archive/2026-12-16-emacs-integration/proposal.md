## Why

Driving the swarm currently means a browser or a terminal on the server
machine. Emacs users live in the editor: submitting the project you're editing,
following the run, and reading the diff without leaving Emacs removes the
context switch entirely — and Emacs (url.el, tabulated-list, diff-mode) has
every building block built in.

## What Changes

- A single-file Emacs package `editors/emacs/dev-swarm.el` (no ELPA
  dependencies, Emacs 27+) talking to a running dev-swarm service over HTTP.
- `M-x dev-swarm-submit`: task prompt + workspace defaulting to the current
  project root (`project.el`) or `default-directory`; opens the follow buffer.
- `M-x dev-swarm-list`: auto-refreshing runs table (tabulated-list-mode) with
  RET opening the run detail.
- Run detail buffer: header (task, status, phase, pipeline source,
  branch/commit), live event tail (timer polling, toggleable), verdicts,
  retry/cancel buttons, diff rendered in `diff-mode`.
- Completion feedback in Echo area (+ desktop notification when available).
- Configurable server URL (`dev-swarm-server`, default `http://127.0.0.1:8765`).

## Capabilities

### New Capabilities
- `emacs-integration`: Self-contained Emacs client (submit, list, detail, follow, retry/cancel, diff-mode rendering) over the service HTTP API.

### Modified Capabilities
<!-- none: additive client, no server changes (uses existing endpoints) -->

## Impact

- New code only: `editors/emacs/dev-swarm.el` (+ a README snippet). Zero server changes — every call maps to an existing endpoint (POST/GET/DELETE/runs, SSE replaced by timer polling since url.el SSE is clunky).
- No new dependencies anywhere (Emacs built-ins only; no python changes).
- Tested by byte-compilation + a mock-server ERT script (no live server needed); UI behavior (browser dashboard) untouched.
