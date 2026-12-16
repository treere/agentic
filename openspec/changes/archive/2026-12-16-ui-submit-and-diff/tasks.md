## 1. Store & service

- [x] 1.1 Add nullable `request` JSON column to runs with `migrate()` on open (existing DBs keep working)
- [x] 1.2 Persist submit parameters at submit time; add internal resubmit-from-record used by retry
- [x] 1.3 Add `--allowed-root` (repeatable) to `serve`, enforce in `POST /runs` (422 outside roots), loud warning when empty
- [x] 1.4 Add `GET /runs/{id}/diff` (merge-base vs branch, stat + truncated unified diff, 404/409 paths)

## 2. Web UI

- [x] 2.1 Add submit view (task, workspace, verify-cmds, model, iterations, push) with server-error display; navigate to live detail on 202
- [x] 2.2 Add retry action on finished runs reusing the persisted request (surface 409 busy)
- [x] 2.3 Render file stat + unified diff in run detail with truncation notice

## 3. Verification

- [x] 3.1 Add automated tests: allowlist accept/reject, retry resubmits identical params, diff endpoint stat/truncation/404/409, migration on old DB, UI hooks for submit/retry/diff
- [x] 3.2 Update README (submit tour, `--allowed-root`, retry, diff, LAN security notes)
