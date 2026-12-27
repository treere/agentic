"""cleanup_on_failure: stash leftovers of failed/cancelled in-place runs."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from dev_swarm import tools_git
from dev_swarm.config import load_pipeline
from dev_swarm.models import Plan, RunConfig
from dev_swarm.orchestrator import Roles, run_pipeline
from dev_swarm.workspace import Workspace

PIPELINE = """
[project]
cleanup_on_failure = {flag}

[[agents]]
name = "planner"
role = "planner"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "boom"
uses = "command"
argv = ["python3", "boom.py"]

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
"""


def _repo(tmp_path: Path, pipeline: str, script: str | None, name: str = "r") -> Path:
    d = tmp_path / name
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "app.py").write_text("VALUE = 1\n")
    if script is not None:
        (d / "boom.py").write_text(script)
    (d / "pipe.toml").write_text(pipeline)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def _stash_list(d: Path) -> str:
    return subprocess.run(["git", "stash", "list"], cwd=d,
                          capture_output=True, text=True).stdout


def _run(d: Path, cancel: threading.Event | None = None, worktree: bool = False):
    roles = Roles(plan=lambda ctx: Plan(summary="p"))
    return run_pipeline("t", str(d), RunConfig(worktree=worktree),
                        load_pipeline(d / "pipe.toml"), roles=roles, cancel=cancel)


DIRTY_BOOM = "open('app.py', 'w').write('VALUE = 2\\n')\nopen('newfile.txt', 'w').write('n\\n')\nimport sys; sys.exit(1)\n"
CLEAN_BOOM = "import sys; sys.exit(1)\n"


def test_failed_run_leftovers_stashed(tmp_path: Path):
    d = _repo(tmp_path, PIPELINE.format(flag="true"), DIRTY_BOOM)
    result = _run(d)
    assert result.outcome == "FAILED"
    assert "leftovers stashed as" in result.error
    assert f"dev-swarm-{result.run_id}" in result.error
    assert any("leftovers stashed" in w for w in result.warnings)
    assert tools_git.status(Workspace(str(d))) == ""  # clean for the next run
    assert (d / "app.py").read_text() == "VALUE = 1\n"  # restored to HEAD
    assert not (d / "newfile.txt").exists()  # untracked stashed away
    assert f"dev-swarm-{result.run_id}" in _stash_list(d)
    assert subprocess.run(["git", "branch", "--show-current"], cwd=d,
                          capture_output=True, text=True).stdout.strip() == "main"


def test_failed_run_without_leftovers_no_stash(tmp_path: Path):
    d = _repo(tmp_path, PIPELINE.format(flag="true"), CLEAN_BOOM, name="clean")
    result = _run(d)
    assert result.outcome == "FAILED"
    assert "leftovers stashed" not in result.error
    assert _stash_list(d) == ""


def test_policy_off_leaves_leftovers_intact(tmp_path: Path):
    d = _repo(tmp_path, PIPELINE.format(flag="false"), DIRTY_BOOM, name="off")
    result = _run(d)
    assert result.outcome == "FAILED"
    assert tools_git.status(Workspace(str(d))) != ""  # dirty remains
    assert (d / "newfile.txt").exists()
    assert _stash_list(d) == ""


def test_cancelled_run_leftovers_stashed(tmp_path: Path):
    script = (
        "open('newfile.txt', 'w').write('n\\n')\n"
        "import time; time.sleep(30)\n"
    )
    d = _repo(tmp_path, PIPELINE.format(flag="true"), script, name="cancel")
    cancel = threading.Event()
    threading.Timer(2.0, cancel.set).start()
    result = _run(d, cancel=cancel)
    assert result.outcome == "CANCELLED"
    assert "leftovers stashed as" in result.error
    assert tools_git.status(Workspace(str(d))) == ""
    assert f"dev-swarm-{result.run_id}" in _stash_list(d)


def test_done_run_never_stashes(tmp_path: Path):
    script = "open('app.py', 'w').write('VALUE = 2\\n')\n"  # exits 0 -> DONE (done_when all waived)
    d = _repo(tmp_path, PIPELINE.format(flag="true"), script, name="done")
    result = _run(d)
    assert result.outcome == "DONE"
    assert tools_git.status(Workspace(str(d))) != ""  # modification stays in tree
    assert _stash_list(d) == ""


def test_worktree_run_never_stashes(tmp_path: Path):
    d = _repo(tmp_path, PIPELINE.format(flag="true"), DIRTY_BOOM, name="wt")
    result = _run(d, worktree=True)
    assert result.outcome == "FAILED"
    assert _stash_list(d) == ""  # temp worktree was removed, nothing stashed in main repo
    assert tools_git.status(Workspace(str(d))) == ""  # main checkout untouched throughout
    assert (d / "app.py").read_text() == "VALUE = 1\n"
