## 1. Run context

- [x] 1.1 Add `AttemptRecord` + attempts list and keyed command-output tails to run context (bounded, secret-safe)
- [x] 1.2 Record an attempt on every step completion (ok and fail), preserving across retry jumps
- [x] 1.3 Build budgeted role briefs (`build_coder_brief`, reviewer context section), newest-first with per-section caps

## 2. Wiring

- [x] 2.1 Feed coder brief (replacing raw feedback string, kept as first line) and reviewer command-output section
- [x] 2.2 Store command step tails into context on both success and failure
- [x] 2.3 Keep routing/budgets untouched (existing retry tests keep passing unmodified)

## 3. Verification

- [x] 3.1 Add automated tests: review verdict arrives whole to coder, command output visible to later steps, budget caps oldest-first, redaction of secrets in briefs, attempts accumulate across retries
- [x] 3.2 Update README (feedback model: what each agent sees) briefly
