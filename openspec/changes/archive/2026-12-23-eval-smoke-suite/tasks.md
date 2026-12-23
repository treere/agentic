## 1. Deterministic eval scenarios

- [x] 1.1 Scripted FunctionModel coder (read tool -> prompted JSON patch) through real pipeline to DONE + fixed file
- [x] 1.2 Risk-gate eval: event ordering classified -> risk_assessed -> approval_requested -> granted -> integrate
- [x] 1.3 Memory recall eval: seeded entry visible in planner context on a fresh run

## 2. Live variant & docs

- [x] 2.1 Env-gated live scenario (mul bugfix, custom model from env file); skipped by default
- [x] 2.2 README note on running the eval suite; StepPersistence deferral rationale recorded in design

## 3. Verification

- [x] 3.1 Full suite green with live scenario skipped; run live scenario once with DEV_SWARM_EVAL_LIVE=1 against the configured gateway
