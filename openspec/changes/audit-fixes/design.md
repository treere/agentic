## Context

Batch of 20 audit findings on the local single-operator deployment. Most
fixes are small and local; three decisions need stating.

## Decisions

### Locking: flock instead of presence file
- Open the same `/tmp/dev_swarm_<digest>.lock` file and take
  `fcntl.flock(LOCK_EX|LOCK_NB)`; keep the fd in a module dict until unlock.
  The OS releases the lock on any process death, so a crash can no longer
  wedge a workspace. Off-Unix fallback keeps the old `O_EXCL` behavior.

### Auth: one shared token, header or query
- `DEV_SWARM_TOKEN` (env or `create_app(auth_token=...)`). Middleware checks
  API routes (`/runs…`, `/projects`) with `hmac.compare_digest` against the
  `X-DevSwarm-Token` header or `?token=` query (EventSource cannot set
  headers). Static UI files stay open — they carry no data. Dashboard JS
  picks the token up from `?token=` once (localStorage) and sends it.
- `serve` with a non-loopback `--host` and no token exits with an error.
  MCP HTTP refuses non-loopback binds outright (no simple token verifier in
  the v2 SDK surface we target); stdio is unaffected.

### Store-dir persistence becomes opt-in
- `RunConfig.store_dir` default `".dev_swarm_runs"` -> `""` (skip). The CLI
  `run` command already passes `--store-dir` explicitly, so `status` keeps
  working there; service/MCP/library runs rely on the SQLite store only.

### Stats/projects without loading blobs
- New light-column queries in `RunStore` (`list_runs_light`,
  `workspace_run_stats`) and a single joined step-signal query using
  `json_extract` for `stats`. `worktree_flags` parses only the `[project]`
  table with tomllib instead of loading the full pipeline (no prompt/skill
  file reads per project per request).

## Risks / Trade-offs

- [flock semantics differ from presence file under NFS /tmp] -> local tool;
  fallback retained.
- [Token in URL query may land in server logs] -> accepted for SSE streams
  on a private LAN; header preferred for API calls.
- [json_extract availability] -> JSON1 is in CPython's bundled SQLite for
  supported versions; tests cover the environment we ship on.
