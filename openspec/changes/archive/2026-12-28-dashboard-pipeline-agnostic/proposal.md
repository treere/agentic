## Why

The dashboard was shaped around the built-in pipeline: Overview always
renders Plan/Test/Review cards (empty "—" for custom pipelines),
the run stepper hardcodes the five canonical phases, command-step
outcomes never reach the Overview, the runs list shows only the macro
phase (not the current step), the submit modal cannot set task_kind /
model / skip_approvals that the API accepts, and live SSE delivery is
gated by a hardcoded event-kind list in the client (new kinds silently
do not arrive live). For OpenSpec-style custom pipelines (author /
verify-author / merge-specs command steps) the UI therefore hides
exactly the information the operator needs.

## What Changes

- **Dynamic step visualization**: the stepper is derived from actual
  step events (step_started/step/step_skipped) in order, with
  done/failed/skipped/current states; macro phases remain only as a
  legacy fallback for runs without step events. Overview Plan/Test/
  Review cards render only when the corresponding data exists.
- **Current step everywhere**: runs list summaries expose
  current_step/current_step_started_at (store columns already exist);
  the phase cell shows the current step. Step pills for command steps
  include the argv from step_started.
- **SSE without a client kind registry**: per-run event streams send
  unnamed events with `kind` inside the JSON payload; the dashboard
  registers one `onmessage` handler (with id dedup). The CLI watch
  already only reads `data:` lines and is unaffected apart from the
  extra field.
- **Run detail enrichment**: kind falls back to the `classified`
  event when no plan exists; risk falls back to the last
  `risk_assessed` event when no review exists; stored
  task_kind/model/skip_approvals are exposed for edit prefill.
- **Submit modal**: task_kind select, optional model input and
  skip-approvals checkbox, wired into submit and queued-edit bodies.
- **Status filter**: QUEUED and INTERRUPTED chips added.

## Capabilities

### Modified Capabilities
- `web-ui`: pipeline-agnostic overview/stepper/list rendering, unnamed-kind SSE consumption, extended submit modal.
- `service-api`: run summaries carry current_step; run detail carries kind/risk fallbacks and stored submit options; per-run SSE payloads carry kind.

## Impact

- Code: `service.py` (SSE format, get_run enrichment), `store.py`
  (light columns), `projects.py` (summary fields), `ui/app.js` +
  `ui/index.html` (stepper, overview conditionals, chips, modal,
  SSE parsing), `cli.py` watch unaffected by format (data-only).
- Compatibility: SSE wire format changes (named events -> data kind);
  the only in-repo consumers (dashboard, CLI watch, tests) are updated
  together. Stored events are unchanged.
