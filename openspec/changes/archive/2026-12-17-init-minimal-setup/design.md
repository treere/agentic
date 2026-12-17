## Context

Onboarding friction is the problem, not missing features: the config
format already supports everything a minimal setup needs (defaults for
tools/prompts per role in `config.py`), but two things force verbosity:
(1) `_check_refs` requires every `agent.<name>` step target to be
defined in `[[agents]]`, and (2) the `init` scaffold copies the entire
default pipeline text instead of emitting only project-specific choices.

## Goals / Non-Goals

**Goals:**
- `cd repo && dev-swarm init` yields a minimal, immediately valid setup.
- The common config a user reads/edits afterwards is ~25 lines.
- Full backward compatibility for existing configs and `--dir` usage.

**Non-Goals:**
- Interactive setup wizard (model choice prompts etc.) — flags/comments only.
- Merging/partial overrides of implicit agents (explicit block = wholesale).
- Changing defaults themselves (tools/prompts per role stay as-is).

## Decisions

### 1. Implicit agents by role name, synthesized at validation
- **Decision:** In `PipelineConfig` validation, before the unknown-agent
  check, append `AgentDef(name=X, role=X)` for every step-referenced
  agent name `X` that (a) is not explicitly defined and (b) is a known
  role. Explicit definitions are untouched and win.
- **Why:** The five roles already have complete defaults in code
  (`DEFAULT_TOOLS`, `DEFAULT_SYSTEM_PROMPTS`, `DEFAULT_PURPOSES`); the
  `[[agents]]` block for a default agent carries zero information.
  Synthesizing at load keeps every downstream consumer unchanged.
- **Alternatives:** Synthesize in `load_pipeline` post-processing —
  equivalent, but validator-local keeps it next to the ref check it
  relaxes. Per-field merging (explicit block overrides only set fields)
  — rejected: wholesale explicit blocks are predictable, and partial
  merge surprises (stale default prompt hiding under a tools override).

### 2. Minimal scaffold is a shipped template, steps-only
- **Decision:** `init` (default) writes one file,
  `.devswarm/pipeline.toml`, containing: header comments (discovery
  precedence, validate command, how to add model/tools/skills/MCP/gate/
  `when`), the five standard steps with `retry_from` wiring, tester
  `argv = ["python3", "-m", "pytest", "-q"]`, `[done_when]` all true.
  No `agents/*.md`, no `skills/example/`.
- **Why:** Steps are the actual per-project decisions (what runs, in
  what order, how failures loop back); everything else has defaults.
  Comments teach the customization paths without emitting dead config.
- **Alternatives:** Emit agents with only `name`/`role` lines — works
  without Decision 1, but still 10 lines of noise and teaches the wrong
  mental model (that blocks are required).

### 3. `--full` preserves today's scaffold verbatim
- **Decision:** `--full` runs the existing init path unchanged (default
  pipeline copy with prompt files inlined as `system_prompt_file`, plus
  example skill).
- **Why:** Users who learned the verbose scaffold (and tests/docs
  referencing it) keep an identical escape hatch; migration is opt-in
  per new repo, never forced on existing ones.
- **Alternatives:** Hard-switch and update all references — cleaner long
  term, but this change should stay reviewable; `--full` can be dropped
  in a later cleanup once minimal proves itself.

### 4. `--dir` defaults to `.` instead of required
- **Decision:** `init` without `--dir` targets the current directory;
  validation (exists, git repo) and `--force` refusal unchanged.
- **Why:** "Launched in a folder" is the onboarding moment; requiring
  `--dir .` is friction with no information.

## Risks / Trade-offs

- [Implicit agents hide which defaults apply] -> Header comments +
  `validate-config` output; defaults are the documented built-ins.
- [Two ways to define an agent (implicit/explicit) confuse] -> Explicit
  always wins wholesale; unknown non-role names still error at load.
- [`--full` scaffold and minimal scaffold drift] -> `--full` reuses the
  existing code path untouched; minimal template is static text covered
  by a load-and-validate test.

## Migration Plan

Additive for configs; `init` default output changes (existing repos
unaffected — init refuses to overwrite without `--force`).
Rollback: use `--full`, or revert the init default.

## Open Questions

- Should minimal `init` also drop a commented `[project]` section
  (worktree/base_branch knobs)? Lean: yes, as comments only — the knobs
  are discoverable without setting them.
