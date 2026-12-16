## 1. Emacs client

- [x] 1.1 Scaffold `editors/emacs/dev-swarm.el`: config group, async request wrapper with error normalization, no external deps
- [x] 1.2 Implement submit (task/region prefill, project-root default, follow buffer opens)
- [x] 1.3 Implement runs list (tabulated-list, auto-refresh timer, RET to detail) and detail buffer (header, phases, verdicts, warnings, branch/commit)
- [x] 1.4 Implement live follow (timer polling, stops on terminal outcome, Echo + desktop notification), retry/cancel actions, diff in `diff-mode`

## 2. Verification & docs

- [x] 2.1 Byte-compile clean on warnings-as-errors; ERT smoke test against a mock HTTP server (submit/list/detail flows, no live service)
- [x] 2.2 Document setup (load-file, `dev-swarm-server`, suggested keybindings) in an `editors/emacs/README.md`
