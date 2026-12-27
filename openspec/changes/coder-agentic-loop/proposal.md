## Why

The coder is single-shot: it reads with tools but must return every
file/edit in one final structured output, applied atomically by the
harness. It cannot write a file, run a targeted check, and fix what
the check complains about within one step — failures restart the step
from the task description, burning minutes and tokens (observed on a
real TypeScript project: 150-230 tool calls per run, late failures
discard the whole attempt's edits).

## What Changes

- Opt-in `[project] coder_write_tools = true`: the coder also gets
  bounded native write tools (`write_file` via the same escape-safe,
  `.git`-rejecting validation as harness writes; content capped).
  With write tools enabled the coder's final structured output is
  summary-only; `changed_files` is derived from git status, and the
  structured `files`/`edits` path is not used.
- The existing `run_check` tool (project `coder_check` argv) lets the
  coder verify its own writes mid-loop and correct them before the
  step returns — write -> check -> fix inside one model call.
- Writes persist incrementally in the working tree, so a step retry
  (or a later step) resumes from the current tree instead of replaying
  the whole attempt; the tester/reviewer gates remain authoritative.

## Capabilities

### Modified Capabilities
- `agent-native-tools`: coder may receive bounded write tools under project opt-in; changed_files derived from git status in that mode.
- `pipeline-config`: `[project] coder_write_tools` setting.

## Impact

- Code: `config.py` (setting), `agent_tools.py` (write tool bounded +
  validated), `agents/base.py` (attach for coder when opted in),
  `agents/coder.py` (tool-mode prompt/result handling; structured
  path unchanged when disabled), `orchestrator.py` (ctx plumbing).
- Trade-off (explicit): write-tool mode gives up validate-all-then-
  apply atomicity for incrementality; reviewer anti-cheat and
  append-only checks still run on the resulting diff. Default off.
