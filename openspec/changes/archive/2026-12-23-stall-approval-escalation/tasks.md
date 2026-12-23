## 1. Escalation core

- [x] 1.1 Per-step failure counts in run context; `stall_gate_after` on RunConfig (default 0)
- [x] 1.2 Loop: at threshold, approval_requested(reason=stall) + waiter; approve resets counter and resumes routing; reject/timeout/no-waiter -> no-progress fail

## 2. Plumbing

- [x] 2.1 Service field + MCP arg + CLI `--stall-gate-after`; resubmit parity

## 3. Verification

- [x] 3.1 Tests: escalate+approve resumes and later succeeds; reject fails no-progress; no waiter falls back to fail; threshold 3 waits for third identical failure; default unchanged
- [x] 3.2 Full suite green
