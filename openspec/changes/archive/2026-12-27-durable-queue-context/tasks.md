## 1. Persistent queue resume

- [x] 1.1 Startup: dead-owner QUEUED rows re-enqueued in created order (params rebuilt from stored requests); corrupt/missing request -> INTERRUPTED with error; RUNNING handling unchanged

## 2. Shared context pack

- [x] 2.1 Build pack after planner step (tree + files_to_touch contents, capped/redacted) on run context; planner prompt uses pack listing when present
- [x] 2.2 Coder brief and reviewer prompt include pack under cap

## 3. Progress events

- [x] 3.1 Throttled `progress` emission in the streaming tool handler (every ~10 tool events, elapsed + count); dashboard kind registered

## 4. Verification

- [x] 4.1 Tests: restart re-enqueues queued runs in order and they execute; corrupt queued row interrupted; pack contents reach coder brief; progress events throttled (count bound)
- [x] 4.2 Full suite green
