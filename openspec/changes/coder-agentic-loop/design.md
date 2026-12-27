## Context

Today coder writes go through `_CoderLLM.files/edits`, applied by the
harness after full in-memory validation (atomicity we deliberately
built). Read tools already let the model explore; `run_check` lets it
run a project check on the *pre-edit* tree only, because edits land
after the call returns.

## Goals / Non-Goals

**Goals:** within one coder call: read -> write -> run_check -> fix,
with bounded, confinement-safe write tools; retries resume from the
already-written tree.

**Non-Goals:** removing the structured-edit path (it stays the default
and the fallback); shell access for the coder beyond the single
configured check argv; auto-approval of writes (reviewer/tester gates
unchanged).

## Decisions

### 1. Write tools are project-opt-in, separate from read
- **Decision:** `[project] coder_write_tools = true` enables a
  `write_file` native tool for the coder role only, routed through the
  same `validate_write_path` protections (escape + `.git` rejection,
  size cap). Parallel to `coder_check` gating `run_check`.
- **Why:** Atomic structured writes are a deliberate safety property;
  incremental writes trade it for loop efficiency and must be chosen
  per project, eyes open.

### 2. Tool-mode result is summary-only; change set derived from git
- **Decision:** When write tools were attached, the coder's structured
  output is `{summary}` (edits/files ignored); `changed_files` comes
  from `git status` after the call, unioned with any structured edits
  if the model also returned them (both paths applied, edits first).
- **Why:** One source of truth for what actually changed on disk;
  mixed-mode models degrade gracefully.

### 3. Retry resumes from the working tree, as today — but now writes survive
- **Decision:** No new checkpoint store: the working tree *is* the
  checkpoint (already true for structured edits after a successful
  apply; write tools extend it to intra-call partial progress).
- **Why:** Retry-from-step-change already restarts the coder with the
  dirty tree + history; incremental writes make each attempt build on
  the last instead of replaying from a pristine tree.

## Risks / Trade-offs

- [Model writes partial/broken files mid-loop] -> run_check in-loop +
  tester/reviewer gates after; worst case is a dirty tree at step end
  (cleanup_on_failure can stash it).
- [Test files rewritten via write tool] -> Reviewer append-only and
  carrier checks still reject; write tool does not bypass them.

## Open Questions

- Should `write_file` require approval-gate style confirmation for
  test-file paths? Deferred; reviewer rejection is the safety net.
