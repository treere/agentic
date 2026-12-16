## Context

Post-change `rich-step-feedback`, a run's context is rich *within* the run but
empty across runs. The store holds every service run's outcome, errors, and
verdicts; the CLI JSON files hold CLI runs. Feeding recent history to agents
is a read-model problem: select, summarize within budget, inject.

## Goals / Non-Goals

**Goals:**
- Planner avoids re-planning approaches that just failed on this project.
- Coder sees "last time this area failed with X" before writing code.
- Zero maintenance: digest is derived, never hand-edited.

**Non-Goals:**
- Persisted MEMORY.md (hand-curated memory is a different feature; derivation wins for v1).
- Cross-project memory (history stays per-workspace).
- Summarization by LLM (template extraction only: deterministic, cheap, auditable).

## Decisions

### 1. Digest from store at submit, newest-first, template-extracted
- **Decision:** Executor queries terminal runs for the exact workspace (limit 5, ≤ ~200 chars per entry: date, outcome, task[:80], failing step or verdict snippet, error[:160]), redacts, joins under a total cap (default 2000 chars). Built once at submit and carried in run context.
- **Why:** Deterministic and inspectable; newest failures are the most relevant ones for the next attempt.
- **Alternatives:** LLM-summarized memory — costs tokens to save tokens, nondeterministic; MEMORY.md maintained by integrator — extra write path and staleness risk.

### 2. Inject at planner prompt and coder brief, not reviewer/integrator
- **Decision:** Planner prompt gains "Recent project history"; coder brief gains a "Project history" section after latest-failure. Reviewer judges the diff in front of it (history would bias verdicts); integrator needs only facts of this run.
- **Why:** Memory informs *planning and fixing*, not judging or committing.
- **Alternatives:** Every agent gets it — noise for reviewer/integrator, token waste.

### 3. History source: service store; CLI opt-in via `--db`
- **Decision:** Service runs always get a digest when history exists. CLI `run` accepts `--db <path>` to reuse a service store read-only; without it, no digest (JSON-file runs are not scanned in v1).
- **Why:** One query engine; CLI-without-service stays simple. The JSON dir is a known, documented gap.
- **Alternatives:** Unify JSON into the store — writes on read paths (see run-history decision), deferred.

### 4. Digest is part of run context, immutable per run
- **Decision:** Built at submit, carried unchanged across retries (attempts still accumulate on top via the existing brief machinery).
- **Why:** Same snapshot philosophy as pipeline/env: mid-run history changes (concurrent runs on other workspaces) must not mutate a running brief.
- **Alternatives:** Rebuild per attempt — fresher but nondeterministic briefs and extra queries per retry.

## Risks / Trade-offs

- [Stale or misleading history steers the agent] → Newest-first + outcome labels make staleness visible; budget keeps it a hint, not a command.
- [Secrets in past errors] → Same redact() pass as command tails before injection.
- [Token overhead on every run] → Capped ~2000 chars (~500 tokens) and only when history exists.

## Migration Plan

Additive: digest builder + context field + two prompt sections. Rollback: omit `--db` / empty store = today's behavior.

## Open Questions

- Should successful runs' summaries also be included (not just failures)? Current design: all terminal runs, failures first by recency — tune after seeing real digests.
