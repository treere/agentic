## 1. Resolution

- [ ] 1.1 `resolve_pipeline(..., pipeline_name=None)`: slug validation, candidate locations, `named:<path>` source, unknown-name error listing searched paths
- [ ] 1.2 `RunConfig.pipeline_name`; Executor precedence (passed > server > named > discovery); retry parity via stored request

## 2. Surfaces

- [ ] 2.1 Service `pipeline_name` field (422 on invalid); MCP `run_submit` argument; library `run_task(pipeline_name=...)`
- [ ] 2.2 CLI `--pipeline` on run/submit

## 3. Verification

- [ ] 3.1 Resolver tests: canonical hit, root fallback, unknown name error, traversal rejected, precedence vs explicit config
- [ ] 3.2 Parity tests: service submit by name + retry keeps name; MCP submit by name; CLI flag parsing
- [ ] 3.3 Full suite green; smoke: repo with bugfix + review pipelines in .devswarm/pipelines/, both invoked by name
