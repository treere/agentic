## Context

The existing run-memory digest (recent terminal runs per workspace,
2000-char budget) is injected into planner and coder briefs. A memory
layer extends it from *outcomes* to *knowledge*: free-text entries an
agent explicitly records, recalled by task relevance.

## Goals / Non-Goals

**Goals:** agents record durable repo knowledge mid-run; later runs
recall the relevant slice within a bounded prompt budget.

**Non-Goals:** embeddings/semantic search (keyword ranking v1);
cross-project sharing (explicitly forbidden); automatic extraction of
memory from run transcripts (explicit `remember` calls only).

## Decisions

### 1. SQLite table in the existing run store, workspace-scoped rows
- **Decision:** `memory_entries(id, workspace_dir, content, tags, source_run, created_at)`; all queries filter by exact resolved workspace.
- **Why:** One store/process model already trusted everywhere; scoping
  by workspace makes cross-project leakage structurally impossible.

### 2. Recall = keyword-ranked, newest-biased, budget-capped
- **Decision:** Tokenize the task into words; score entries by overlap
  (title/content/tags), take top entries within the existing digest
  budget (memory section capped ~1000 chars inside the 2000 total).
- **Why:** Deterministic, no embedding dependency; task-driven relevance
  beats recency-only injection.
- **Alternatives:** BM25/embeddings — revisit if keyword recall proves
  noisy in practice.

### 3. `remember` is a native tool gated on store availability
- **Decision:** `build_read_toolset` gains an optional memory writer;
  `run_agent_llm` attaches `remember` only when the run context carries
  a store (service/MCP/Executor runs). Content capped at 500 chars;
  entries tagged with the source run id for audit.
- **Why:** Explicit agent-authored memory is auditable (tool call in
  history) vs silent transcript mining; CLI foreground without a store
  simply lacks the tool.

### 4. Injection reuses the digest channel
- **Decision:** `build_digest` gains the task and appends a
  `Project memory:` section (top-ranked entries) to the existing digest
  string consumed by planner prompt + coder brief.
- **Why:** One bounded channel, already redacted and budgeted; no new
  prompt plumbing.

## Risks / Trade-offs

- [Agent writes noisy/wrong memory] -> Bounded injection + source audit;
  `memory_list` visibility; keyword relevance limits blast radius.
- [Secrets recorded into memory] -> Content passes through existing
  redaction registration (env secrets) at injection time via digest
  redact call; entries inherit store protections.

## Open Questions

- TTL/eviction when entries exceed a few hundred per workspace:
  defer until real usage shows it; listing is capped meanwhile.
