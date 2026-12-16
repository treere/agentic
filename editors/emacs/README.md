# dev-swarm for Emacs

Single-file, dependency-free client for a dev-swarm service. Emacs 27.1+,
built-ins only (`url`, `json`, `tabulated-list`, `diff-mode`, `project`).

## Setup

```elisp
;; in your init.el
(load-file "/path/to/dev-swarm.el")
(setq dev-swarm-server "http://127.0.0.1:8765")  ; or your LAN host
```

Suggested keybindings (we set no global keys):

```elisp
(keymap-global-set "C-c s s" #'dev-swarm-submit)
(keymap-global-set "C-c s l" #'dev-swarm-list)
```

## Use

- `M-x dev-swarm-submit` — task (active region pre-fills it), workspace
  defaults to the current project root. Opens the run buffer, which follows
  the run live (polling, stops on terminal outcome, desktop notification
  when available).
- `M-x dev-swarm-list` — auto-refreshing runs table; `RET` opens a run,
  `g` refreshes.
- In a run buffer: **Retry** (finished runs), **Cancel** (active runs),
  **Show diff** (renders the branch patch in `diff-mode`).

Customize: `dev-swarm-server`, `dev-swarm-refresh-interval`,
`dev-swarm-notify`. No auth — same localhost/trusted-LAN assumption as the
dashboard.

## Test

```bash
cd editors/emacs
emacs -Q --batch -L . -l dev-swarm-test.el -f ert-run-tests-batch-and-exit
emacs -Q --batch -L . --eval "(setq byte-compile-error-on-warn t)" \
  -f batch-byte-compile dev-swarm.el
```
