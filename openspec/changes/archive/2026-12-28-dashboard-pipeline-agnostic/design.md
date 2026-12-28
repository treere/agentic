## Context

Overview hardcoded Plan/Test/Review cards and a canonical-phase
stepper (app.js CANON). Step outcomes for command steps exist only as
events. The runs-list SSE already sends unnamed data payloads; the
per-run SSE sends named events, forcing a client-side KINDS registry
for EventSource listeners. Run summaries omit current_step although
the runs table carries it since step_started landed.

## Goals / Non-Goals

**Goals:** everything in Overview/list/stepper derived from events
and config data; no client-side kind registry gating live delivery;
modal parity with the submit API fields operators actually need
(task_kind for when-routed apply-only pipelines, model override,
skip_approvals).

**Non-Goals:** redesigning the page layout or adding views; exposing
the full pipeline step list in the run detail (the Configuration card
already lists steps from config).

## Decisions

### 1. Stepper from events, phases only as legacy fallback
- **Decision:** Build ordered unique step names from
  step_started/step/step_skipped events; last state per step wins
  (retry overwrites failed with current/done). If a run has no step
  events, fall back to the previous phase-history rendering.
- **Why:** Works for every pipeline shape with zero backend change
  and stays truthful under retries.

### 2. Unnamed SSE events with kind in payload
- **Decision:** `_event_stream` yields `data: {<payload>, "kind": k}`
  (kind injected last so it cannot be spoofed by payload keys) and a
  terminal `{"kind": "done"}` data payload. Dashboard uses one
  `onmessage` handler with event-id dedup; CLI watch reads data lines
  only and keeps working.
- **Why:** Removes the client registry that silently drops new kinds;
  the runs-list feed already proved the unnamed pattern in this UI.

### 3. Kind/risk fallbacks from events server-side
- **Decision:** `get_run` scans the run's events (bounded by the
  per-run cap) for the latest classified / risk_assessed payloads and
  exposes classified_kind / assessed_risk(_reason); the UI prefers
  plan/review values and falls back to these.
- **Why:** Pipelines without planner/reviewer still classify and
  risk-assess (routing/gates), and the header should show it.

## Risks / Trade-offs

- [External SSE consumers expecting named events break] -> in-repo
  consumers updated together; payloads remain self-describing.
- [get_run scans up to 2000 events per detail request] -> bounded by
  the store's per-run cap; detail views are operator-paced.
