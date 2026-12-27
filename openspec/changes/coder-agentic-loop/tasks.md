## 1. Write tool & tool-mode coder

- [ ] 1.1 `write_file` native tool (validate_write_path, size cap) gated by `[project] coder_write_tools`; attach for coder alongside read/run_check tools
- [ ] 1.2 Tool-mode result handling: summary-only output accepted; changed_files from git status ∪ structured edits; prompt instructs write+check loop when tools attached

## 2. Verification

- [ ] 2.1 Tests: scripted model writes via tool then run_check then fixes, pipeline DONE with correct file; write tool rejects .git/escape; mode off keeps atomic structured path (existing tests unchanged)
- [ ] 2.2 Full suite green; live smoke on scratch repo with coder_write_tools on (custom gateway via prompted stage)
