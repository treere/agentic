## Context

Pipeline loading today is caller-driven: `load_pipeline(path_or_None)` with the
path from `--config` or the server startup flag, resolved once per process
(service) or per invocation (CLI). The workspace is just a directory the tools
operate on — the system never reads configuration from it. Flipping that means
resolution must happen per submit (workspaces differ per request) and the result
must be pinned for the run's lifetime.

## Goals / Non-Goals

**Goals:**
- One obvious place: `<workspace>/devswarm.toml`, same schema, reviewable in PRs.
- Predictable precedence a user can recite: flag > project file > default.
- Per-submit resolution so one service serves many configured projects.
- Fast, precise failure when the project file is broken (path + reason, before anything runs).

**Non-Goals:**
- Merging project file with `--config`/defaults (one winner, whole file — same rule as today).
- Watching the file for changes mid-run (snapshot at submit; restart the run to pick up edits).
- Remote/URL configs (local files only).
- Per-branch or per-directory configs inside one repo (root file only).

## Decisions

### 1. File name `devswarm.toml` at the workspace root
- **Decision:** Exactly `<root>/devswarm.toml`, no hidden dir, no search in parents.
- **Why:** Visible, obvious, `git`-friendly; root-only keeps resolution O(1) and unambiguous (no "which parent won" surprises).
- **Alternatives:** `.devswarm/pipeline.toml` — hidden, and a directory invites scope creep (logs, state) into the repo.

### 2. Precedence: flag > project file > default
- **Decision:** Explicit `--config` always wins; else project file if present and valid; else built-in default. Server `serve --config` keeps its current meaning (override for all submits).
- **Why:** Explicit beats implicit; project beats global; the default keeps zero-config working. One sentence, no matrix.
- **Alternatives:** Project file beating the flag — surprising when debugging ("why did my --config not apply?").

### 3. Resolve per submit, snapshot for the run
- **Decision:** Executor resolves and parses at `submit()` time; the parsed `PipelineConfig` object travels with the run (in-memory + source path recorded). Mid-run file edits don't affect in-flight runs.
- **Why:** Correct under concurrency (two runs, two projects, no shared mutable global); deterministic replay from the recorded source.
- **Alternatives:** Resolve per step — picks up edits mid-run, i.e. the pipeline changes under a running agent. No.

### 4. Broken project file = rejected submit, not fallback
- **Decision:** Unparseable/invalid `devswarm.toml` → submit fails (CLI exit 2 / HTTP 422) naming path + reason. Never silently fall back to default.
- **Why:** Silent fallback hides a broken config and runs the wrong pipeline — worse than refusing. The error *is* the documentation.
- **Alternatives:** Warn + default — convenient once, catastrophic the day it matters.

### 5. `init` scaffolds, never overwrites silently
- **Decision:** `dev-swarm init --dir REPO` writes the default pipeline with a header comment explaining the file; existing file → error unless `--force`.
- **Why:** Starting from a working, commented example beats a blank page; refusing overwrite protects hand edits.
- **Alternatives:** Interactive wizard — nice, but a commented file is enough for v1.

### 6. Record the source on the run
- **Decision:** Store `pipeline_source` (`explicit:<path>`, `project:<path>`, `default`) in the persisted submit request; surface in `GET /runs/{id}` and the UI detail.
- **Why:** "Which pipeline ran this?" must be answerable after the fact — debugging and audit need it.
- **Alternatives:** Log-only — invisible from the UI/API later.

## Risks / Trade-offs

- [Agents can edit devswarm.toml mid-run] → Harmless by construction (snapshot at submit); next run picks it up, which is the desired loop (agents improving their own process is a feature, reviewable in git).
- [Untrusted repos] → Config is trusted like code; allowlist still decides *which* repos the service touches. Document that `serve` over untrusted checkouts means trusting their pipeline too.
- [Stale default for old workspaces] → No change: no file = default, as today.
- [Step model for a provider with no credentials] → Same as today: the model call fails, the step fails with the provider error, retry policy applies. Validate availability with a cheap run, not at load.

### 7. Per-step `model` override (step > agent > run)
- **Decision:** Optional `model` on agent steps; `resolve_model()` precedence becomes `step.model or agent_def.model or config.model`. Empty everywhere = heuristic fallback, as today.
- **Why:** Model needs vary by step (cheap planner, strong reviewer, Codex subscription for coder-only). One field, no new files/flags, composes with the existing two levels.
- **Alternatives:** Per-role global models — coarser, can't do "strong reviewer only on the risky pipeline"; per-submit model map — another transport field for what is pipeline content.

## Migration Plan

Additive + one behavior note: resolution gains a middle step that triggers only when the file exists. Rollout: resolver → step-model field + resolution order → executor/service wiring → CLI (`init`, `--config` docs) → UI source display. Rollback: delete/rename `devswarm.toml`.

## Open Questions

- Should `init` also offer a minimal (verify-only) vs full template (`--minimal` flag)?
- Show a config warning in the UI when a run used the bare default (nudge to commit a project file)?

