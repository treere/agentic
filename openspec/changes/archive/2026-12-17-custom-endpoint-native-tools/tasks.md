## 1. Configuration

- [x] 1.1 Add `AgentDef.native_tools: Literal["auto","on","off"] = "auto"` with load validation

## 2. Probe & degrade in try_llm

- [x] 2.1 Custom branch: when toolsets present and mode != off and model not remembered-unsupported, attempt structured+tools call (history/cancel/deps plumbed as on the stock path)
- [x] 2.2 Failure classification: compat-class (ModelFeatureUnsupportedError, ModelHTTPError 4xx) -> degrade + remember model (module set in llm.py) + one log warning; other exceptions -> degrade this call only; RunCancelled/ModelConfigError always propagate
- [x] 2.3 `on` mode: no degrade, failures propagate; `off`: straight to text path

## 3. Verification

- [x] 3.1 Fake-agent tests: compat failure degrades to text success and is remembered (second call does not re-probe); transient failure degrades but is not remembered; RunCancelled propagates without fallback; off never probes; on propagates
- [x] 3.2 Full suite green
- [x] 3.3 Live smoke on a scratch repo via the configured custom gateway: coder step shows tool usage (or a remembered degradation log line proving the gateway rejected tools)
