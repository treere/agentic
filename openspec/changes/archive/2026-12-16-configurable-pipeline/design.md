## Context

Today `orchestrator.py` hardcodes `PLAN→IMPLEMENT→TEST→REVIEW→INTEGRATE→DONE`
with the retry loop, and each agent module hardcodes its system prompt and
fallback behavior. `RunConfig` carries only scalar knobs. Operators cannot add a
step (e.g. deterministic lint/format), reorder phases, or change an agent's
personality without editing source. The service (`serve`) and CLI both funnel
through `run_task()`/`run_orchestration()`, so a config layer at that level
covers every entrypoint.

## Goals / Non-Goals

**Goals:**
- One TOML file defines the team (agents) and the process (pipeline steps).
- Deterministic steps are first-class (run command, fail with message), not
  disguised as agent work.
- Default config = today's behavior, byte-for-byte in outcome; no config → no change.
- Invalid configs fail fast with actionable errors, before any workspace is touched.

**Non-Goals:**
- A GUI config editor or config hot-reload on the running service (restart to apply).
- Turing-complete pipeline language (no expressions/loops in config; bounded steps only).
- Custom output schemas per agent in config (output contracts stay typed in code).
- Per-submit pipeline upload via API (server loads one config at startup; submit may only select among preloaded named configs — deferred, see open questions).

## Decisions

### 1. TOML parsed with stdlib `tomllib`
- **Decision:** Config format is TOML, parsed with stdlib `tomllib` (Python ≥ 3.11; project requires ≥ 3.10 — gate with a clear error or fallback parser on 3.10).
- **Why:** Human-writable, no new dependency (ponytail: stdlib first).
- **Alternatives:** YAML — friendlier multiline strings but needs PyYAML; JSON — no comments, noisy for prompts.

### 2. Two-section schema: `[[agents]]` + `[[steps]]`
- **Decision:** `[[agents]]` entries: `name`, `purpose`, `system_prompt`, optional `model`, `tools` (allowlist from a fixed vocabulary: `read`, `write`, `command`, `git_read`, `git_write`). `[[steps]]` entries: `name`, `uses` (`agent.<name>` or `command.<id>`/`fail`), step params (`command = [...]`, `retry`, `on_fail = "retry_step|abort"`), and which context keys they read/write.
- **Why:** One file, obvious mapping to runtime objects; tool allowlist keeps role separation enforceable.
- **Alternatives:** Separate files per agent — more files to keep in sync for v1.

### 3. Interpreter, not code generation
- **Decision:** The orchestrator becomes a small interpreter over the step list: run step → typed result → route on success/failure per step policy → enforce a `done_when` condition block at the end.
- **Why:** Bounded, inspectable, testable; config stays data.
- **Alternatives:** Generating Python from config — powerful but unauditable.

### 4. Deterministic step registry with two builtins
- **Decision:** v1 builtins: `command` (run argv in workspace, fail on nonzero/timeout, capture tail) and `fail` (abort with message, for explicit gates). Agent steps reuse existing role implementations parameterized by the agent definition.
- **Why:** Covers "run formatter/linter/tests deterministically" without an LLM round-trip; smallest registry that proves the concept.
- **Alternatives:** Full shell-script steps with conditionals — deferred until a real need appears.

### 5. Pydantic validation with actionable errors + `validate-config`
- **Decision:** Config schema is Pydantic models; loader reports every problem (unknown agent ref, unknown tool, bad transition) with file/line-ish context; `dev-swarm validate-config file.toml` exits non-zero with the same report.
- **Why:** Fail before touching the workspace; same code path for CLI, service, and validator.
- **Alternatives:** Lazy errors at step runtime — confusing mid-run failures.

### 6. Default config embedded, overrides by file
- **Decision:** `dev_swarm/default_pipeline.toml` reproduces today's flow and agents; `--config path` (CLI `run`/`serve`) replaces it wholesale (no deep merge in v1).
- **Why:** Backwards compatible; merge semantics are a classic source of surprise — whole-file replace is predictable.
- **Alternatives:** Layered merge (base + overlay) — nice, but ambiguous; defer.

## Risks / Trade-offs

- [Config circumvents role separation (e.g. reviewer with `write`)] → Allowlist is validated, but dangerous combos are the operator's choice; reviewer-like steps warn when granted mutation tools.
- [Exotic pipelines break definition of done] → `done_when` requires plan + passing verification + approval + commit by default; weakening it requires explicit config and is surfaced in run records.
- [Python 3.10 lacks `tomllib`] → Require ≥ 3.11 in pyproject OR ship a clear error; decision at implementation (bump to 3.11 is one line).
- [Prompt-in-config secret leakage] → Prompts are operator-authored; redaction still applies to tool args, not to configured prompt text.

## Migration Plan

Additive: new `config.py` + `pipeline.py`, orchestrator gains a config-driven path with the old flow as default. Rollout: schema → loader/validator → deterministic steps → agent parameterization → interpreter → CLI flags → service wiring. Rollback: omit `--config`; behavior identical.

## Open Questions

- Bump `requires-python` to ≥ 3.11 for `tomllib`, or vendor a fallback for 3.10?
- Should `POST /runs` accept a `config` name when the server preloads several?
- Multiline prompts in TOML (`'''` strings) — ergonomic enough, or support `prompt_file` references?
