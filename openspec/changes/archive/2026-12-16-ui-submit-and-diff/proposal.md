## Why

The dashboard is read-only: to start work you need a terminal on the server
machine. From another device on the LAN (the actual demo setup) you can watch
but not act. Adding submit + retry + a diff viewer turns the UI from a monitor
into the primary way to drive the swarm — with the server-side guardrail (workspace
allowlist) that makes LAN exposure acceptable.

## What Changes

- A submit view in the dashboard (task, workspace, verify commands, model,
  max-iterations, push flag) that posts to the service and jumps to the live
  run detail.
- A retry action on finished/failed runs: resubmits the identical request as a
  new run (the original submit parameters are persisted with the run record).
- A diff viewer: new `GET /runs/{id}/diff` endpoint returning the branch diff
  (stat + truncated unified diff) rendered in the run detail.
- A workspace allowlist on the service (`--allowed-root`, repeatable): submits
  outside the roots are rejected with 422. Without roots the service keeps the
  current behavior but logs a loud startup warning.

## Capabilities

### New Capabilities
- `ui-submit`: Submit form + retry action in the dashboard, backed by persisted submit parameters.
- `ui-diff`: Branch diff endpoint and in-detail diff viewer (stat + truncated unified diff).

### Modified Capabilities
- `service-api`: `POST /runs` enforces the workspace allowlist (422 outside roots); run records persist the original submit request for retry.

## Impact

- New code: submit/diff views in `index.html`, diff endpoint (git via tool layer), `request` column on the run store (with lightweight migration), `--allowed-root` plumbing through `serve`/service/executor.
- Existing behavior: unchanged when no roots are configured (warning logged); CLI/API clients unaffected except allowlist enforcement.
- Security: allowlist closes arbitrary-path submits from LAN browsers; diff endpoint is read-only.
