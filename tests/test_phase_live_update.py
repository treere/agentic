"""Live phase projection: phase events update runs.phase/iterations while active."""

from __future__ import annotations

from pathlib import Path

from dev_swarm.store import RunStore


def test_phase_event_updates_row_while_running(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("r1", "t", "/tmp/ws")  # outcome RUNNING, phase plan (default)
    assert store.get_run("r1")["phase"] == "plan"

    store.append_event("r1", "phase", {"phase": "implement", "iteration": 0})
    row = store.get_run("r1")
    assert row["phase"] == "implement" and row["iterations"] == 0

    store.append_event("r1", "phase", {"phase": "test", "iteration": 2})
    row = store.get_run("r1")
    assert row["phase"] == "test" and row["iterations"] == 2

    # missing iteration preserves the counter
    store.append_event("r1", "phase", {"phase": "review"})
    row = store.get_run("r1")
    assert row["phase"] == "review" and row["iterations"] == 2

    # empty phase ignored
    store.append_event("r1", "phase", {"phase": ""})
    assert store.get_run("r1")["phase"] == "review"


def test_phase_event_ignored_after_terminal(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("r1", "t", "/tmp/ws", outcome="DONE")
    store.update_run("r1", {"phase": "done", "iterations": 3})
    store.append_event("r1", "phase", {"phase": "implement", "iteration": 9})
    row = store.get_run("r1")
    assert row["phase"] == "done" and row["iterations"] == 3


def test_phase_event_updates_queued_row(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("r1", "t", "/tmp/ws", outcome="QUEUED")
    store.append_event("r1", "phase", {"phase": "plan", "iteration": 0})
    assert store.get_run("r1")["phase"] == "plan"


def test_phase_event_non_dict_payload_does_not_crash(tmp_path: Path):
    store = RunStore(tmp_path / "db.sqlite")
    store.create_run("r1", "t", "/tmp/ws")
    store.append_event("r1", "phase", ["not", "a", "dict"])  # type: ignore[arg-type]
    assert store.get_run("r1")["phase"] == "plan"
