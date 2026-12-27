"""Dashboard terminal-run event replay (regression: empty Events/Overview)."""

from __future__ import annotations

from pathlib import Path

APP_JS = Path("dev_swarm/ui/app.js").read_text()


def test_terminal_runs_load_events_once_before_render():
    assert "async function loadEventsOnce(runId)" in APP_JS
    assert "if (term) await loadEventsOnce(runId);" in APP_JS
    assert "state.eventsLoadedRuns" in APP_JS  # one-shot guard + dedupe by id
    assert "seenIds" in APP_JS


def test_follow_run_terminal_branch_replays():
    assert "if (!live) { loadEventsOnce(runId); return; }" in APP_JS


def test_all_emitted_kinds_are_registered():
    for kind in ("step", "step_skipped", "classified", "risk_assessed",
                 "memory_recalled", "budget_warning", "cleanup",
                 "cleanup_failed", "worktree_cleanup_failed",
                 "tool_call", "tool_result", "approval_requested",
                 "approval_granted", "approval_rejected", "approval_timeout",
                 "submitted", "phase", "retry", "failed", "done",
                 "cancelled", "interrupted", "result"):
        assert f'"{kind}"' in APP_JS, kind


def test_events_dropdown_unions_present_and_known_kinds():
    assert "...KINDS" in APP_JS
    # after loading, the active tab is repainted (dropdown rebuilt)
    assert "renderTab(state.currentRun)" in APP_JS
