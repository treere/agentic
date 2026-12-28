## 1. Backend data

- [x] 1.1 Light run columns + present_summary expose current_step/current_step_started_at
- [x] 1.2 get_run enriches task_kind/model/skip_approvals from the stored request and classified_kind/assessed_risk from events
- [x] 1.3 Per-run SSE sends unnamed data payloads with kind injected; terminal done as data payload

## 2. Dashboard UI

- [x] 2.1 Stepper derived from step events (done/failed/skipped/current), legacy phase fallback
- [x] 2.2 Overview Plan/Test/Review cards only when data present; command pills show argv; runs list phase cell shows current step; QUEUED/INTERRUPTED filter chips
- [x] 2.3 SSE consumption via onmessage with id dedup; events-tab parsers read kind from payload
- [x] 2.4 Submit modal gains task_kind, model and skip-approvals fields (submit + queued edit prefill)

## 3. Verification

- [x] 3.1 Tests: summary current_step, get_run fallbacks, SSE wire format; node --check on app.js
- [x] 3.2 Full suite green; archive change
