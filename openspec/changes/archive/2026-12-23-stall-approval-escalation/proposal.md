## Why

The no-progress guard stops hopeless loops by failing the run — but
some stalls are semantic deadlocks a human can break in seconds
(reviewer vs. test reality, ambiguous scope), where failing wastes the
whole run. Escalating the stall to an approval gate turns the stop
into a question: continue (reset the counter), or abort as today.

## What Changes

- New run option `stall_gate_after` (default 0 = today's behavior):
  when the identical-failure count for a step reaches the threshold
  (>= 2), the run pauses on an approval gate (`approval_requested`
  with reason `stall`) instead of failing immediately.
- Approve -> failure counter for that step resets and normal retry
  routing continues. Reject, timeout, or no waiter available -> the
  existing no-progress failure.
- Exposed on all submit surfaces (service field, MCP arg, CLI
  `--stall-gate-after`, `RunConfig`) and preserved across retries.

## Capabilities

### Modified Capabilities
- `human-approval-gates`: gates can also be raised by stall escalation, not only static step gates.
- `budget-and-stall-guards`: no-progress stop gains an escalation threshold before failing.

## Impact

- Code: `models.py` (field), `orchestrator.py` (per-step failure counts,
  escalation branch), `events.py` (ApprovalEvent reason), `executor.py`
  (resubmit parity), `service.py`/`mcp_server.py`/`cli.py` (plumbing).
- Behavior: default 0 preserves current fast-fail exactly.
