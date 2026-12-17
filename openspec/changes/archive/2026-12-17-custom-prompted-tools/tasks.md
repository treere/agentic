## 1. Prompted stage

- [x] 1.1 Split degradation memory into structured-unsupported vs tools-unsupported sets in llm.py
- [x] 1.2 try_llm custom ladder: structured+tools -> prompted+tools -> text-only, same-call degradation, transient vs compat classification, cancel/config never degrade

## 2. Verification

- [x] 2.1 Fake-agent tests: stage1 compat fail -> stage2 success (tools seen); stage2 compat fail -> text; transient at stage1 -> one-call degrade without memory; cancel propagates at any stage
- [x] 2.2 Full suite green
- [x] 2.3 Live smoke on the configured gateway: coder step logs show tools>0 with prompted output (or a stage-3 degradation log proving tool calls themselves are rejected)
