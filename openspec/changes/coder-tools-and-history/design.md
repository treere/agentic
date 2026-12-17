## Context

Verified against the installed pydantic-ai 2.81: `Agent` accepts
`deps_type`, `toolsets`, `capabilities`, and `retries` at construction;
`run_sync`/`run` accept `message_history`, `deps`, `usage_limits`, and
`cancellation_token`; `FunctionToolset` takes plain functions whose first
parameter may be a `RunContext[Workspace]`; `CancellationToken` has a
no-arg constructor with `cancel()`/`cancelled()`. Today `try_llm` swallows
all exceptions into heuristic fallback except `ModelConfigError`.

## Goals / Non-Goals

**Goals:**
- Planner/coder models can read the target code before deciding/patching.
- Retries continue the same conversation per agent within a run.
- Cancel interrupts model calls; cancelled calls never fall back silently.
- Pin the framework major version we now depend on more deeply.

**Non-Goals:**
- Native write tools (atomic structured-output writes stay).
- `UsageLimits` enforcement, streaming, embeddings, web tools, compaction
  (identified as follow-ups; compaction becomes relevant if histories grow
  long in practice).
- Changing the heuristic (no-model) behavior in any way.

## Decisions

### 1. Read toolset gated by the existing `read` tool grant
- **Decision:** In `run_agent_llm`, when the agent's resolved tools
  include `read` and a model is configured, attach the read
  `FunctionToolset` (deps = `ctx.ws`). No new config field.
- **Why:** `tools = ["read", ...]` already declares "this agent may look
  at the workspace"; reusing it keeps one vocabulary. Removing `read`
  is the opt-out, consistent with `REQUIRED_TOOLS` validation.
- **Alternatives:** New `native_tools = true` flag — a second switch for
  the same fact.

### 2. Tools are read-only; writes remain structured output
- **Decision:** Toolset = `read_file` (bounded chars), `list_files`
  (bounded count, pruned dirs), `grep` (bounded matches, skips `.git`).
  Coder writes still return `_CoderLLM.files/edits` applied atomically.
- **Why:** Preserves the atomic-apply and minimal-diff guarantees the
  reviewer/heuristics rely on; a model-authored write tool would bypass
  both. Read access fixes the actual problem (blind patching).

### 3. History keyed per agent in the run context, plumbed through both paths
- **Decision:** `_RunContext.histories: dict[agent_name, list[ModelMessage]]`.
  `AgentContext.message_history` is seeded from it before the step and
  harvested back (`result.all_messages()`) after, for both the direct
  (`try_llm`, incl. custom text path) and MCP-attached (`asyncio.run`)
  paths. The coder brief keeps being built (other agents' outputs are
  not in this conversation).
- **Why:** Keying by agent (not step) matches how retries revisit the
  same role; harvesting `all_messages` is the SDK's supported pattern.
- **Alternatives:** One history for the whole run including tester/
  reviewer turns — mixes roles into one conversation and inflates every
  prompt; per-agent histories mirror the role separation.

### 4. Cancellation bridged with a watcher thread; RunCancelled never falls back
- **Decision:** When the caller supplies a `threading.Event` cancel, a
  daemon watcher thread waits on it and calls `token.cancel()`. The
  token is passed to the model call. `RunCancelled` is re-raised by
  `try_llm` (like `ModelConfigError`), and step handlers treat it via
  the existing cancel check — crucially, no heuristic fallback runs.
- **Why:** `CancellationToken` has no constructor-from-event API; a
  one-shot watcher thread is the standard bridge and costs nothing when
  unset. Re-raising prevents the write-AGENT_RUN.md fallback from firing
  on a cancelled call.
- **Alternatives:** Polling for cancel between generation chunks —
  `run_sync` is opaque; the token is the SDK's sanctioned mechanism.

### 5. Pin majors now
- **Decision:** `pydantic-ai>=2.81,<3`.
- **Why:** This change binds to 2.x-only surfaces (capabilities-era API,
  toolsets modules). The `mcp` rename incident showed unbounded pins break
  silently; `<3` fails loudly at install time instead.

## Risks / Trade-offs

- [Tool-calling decides to explore instead of answering] -> Tool retries
  bound the loop; structured output still required at the end; heuristic
  fallback unchanged when no model/tool support.
- [History grows token cost per retry] -> Visible in existing usage
  accounting and budget checks; compaction is the documented follow-up.
- [Custom endpoints without tool support] -> Toolset attach only on
  paths that support tools (stock + custom chat via `tool_choice=auto`);
  the text-parse path simply runs tool-less as today.
- [Watcher thread per model call] -> Daemon, one-shot, exits with the call.

## Migration Plan

Additive: agents without `read` or without a model behave exactly as
today. Rollback: remove `read` from the agent's tools (or revert).

## Open Questions

- Should planner also get `grep`, or is list+read enough there? Lean:
  same toolset for both; cost is one more tool schema.
- History cap: rely on run token budget for v1; revisit with Compaction
  capability if long histories hurt in practice.
