"""Configurable pipeline: loader, interpreter, deterministic steps, DoD."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dev_swarm.api import run_task
from dev_swarm.cli import main as cli_main
from dev_swarm.config import PipelineConfig, load_pipeline
from dev_swarm.models import CodeChange, Plan, ReviewVerdict, RunConfig, TestReport
from dev_swarm.orchestrator import Roles, run_orchestration

MIN_AGENTS = """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"
purpose = "Custom purpose."
system_prompt = "Custom personality: be terse."
tools = ["read", "write"]
"""


def write_cfg(tmp_path: Path, body: str, name: str = "p.toml") -> str:
    p = tmp_path / name
    p.write_text(body)
    return str(p)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    d = tmp_path / "repo"
    d.mkdir()
    subprocess.run(["git", "init", "-qb", "main"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=d, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
    (d / "README.md").write_text("hi\n")
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
    return d


def test_default_config_matches_builtin_flow():
    cfg = load_pipeline(None)
    assert [a.name for a in cfg.agents] == ["planner", "coder", "tester", "reviewer", "integrator"]
    assert [s.name for s in cfg.steps] == ["plan", "implement", "test", "review", "integrate"]
    assert cfg.done_when.model_dump() == {"plan": True, "tests_passed": True, "approved": True, "committed": True}


def test_default_pipeline_end_to_end(git_repo: Path):
    cfg = load_pipeline(None)
    cfg.steps[2].argv = ["true"]  # the default "test" step, verification declared in TOML
    res = run_task("cfg parity", str(git_repo), RunConfig(), pipeline=cfg)
    assert res.outcome == "DONE", res.error
    assert res.phase_history == ["plan", "implement", "test", "review", "integrate", "done"]


def test_custom_personality_reaches_agent(git_repo: Path, tmp_path: Path):
    seen: dict = {}
    cfg_path = write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""")
    def fake_code(ctx, plan, fb):
        seen["prompt"] = ctx.agent_def.system_prompt
        seen["purpose"] = ctx.agent_def.purpose
        seen["model"] = ctx.agent_def.model
        return CodeChange(summary="c", changed_files=[])
    roles = Roles(plan=lambda ctx: Plan(summary="s"), code=fake_code)
    res = run_orchestration("t", str(git_repo), RunConfig(), roles=roles,
                            pipeline=load_pipeline(cfg_path))
    assert res.outcome == "DONE", res.error
    assert seen["prompt"] == "Custom personality: be terse."
    assert seen["purpose"] == "Custom purpose."
    assert any("waived" in w for w in res.warnings)


def test_command_step_pass_and_fail(git_repo: Path, tmp_path: Path):
    ok_cfg = write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "lint"
uses = "command"
argv = ["true"]

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""", "ok.toml")
    res = run_task("t", str(git_repo), RunConfig(), pipeline=load_pipeline(ok_cfg))
    assert res.outcome == "DONE", res.error
    assert "command" in res.phase_history  # command steps appear under their own phase

    bad_cfg = write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "lint"
uses = "command"
argv = ["false"]

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""", "bad.toml")
    res = run_task("t", str(git_repo), RunConfig(), pipeline=load_pipeline(bad_cfg))
    assert res.outcome == "FAILED"
    assert "command step 'lint' failed" in res.error


def test_fail_step_aborts(git_repo: Path, tmp_path: Path):
    cfg_path = write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "gate"
uses = "fail"
message = "humans only beyond this point"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""")
    res = run_task("t", str(git_repo), RunConfig(), pipeline=load_pipeline(cfg_path))
    assert res.outcome == "FAILED"
    assert "humans only" in res.error


def test_invalid_configs_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="unknown agent"):
        load_pipeline(write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "x"
uses = "agent.ghost"
""", "a.toml"))
    with pytest.raises(ValueError, match="unknown tool"):
        load_pipeline(write_cfg(tmp_path, """
[[agents]]
name = "planner"
role = "planner"
tools = ["telepathy"]
""", "b.toml"))
    with pytest.raises(ValueError, match="duplicate agent"):
        load_pipeline(write_cfg(tmp_path, """
[[agents]]
name = "same"
role = "planner"

[[agents]]
name = "same"
role = "coder"
""", "c.toml"))
    with pytest.raises(ValueError, match="needs 'argv'"):
        load_pipeline(write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "lint"
uses = "command"
""", "d.toml"))
    with pytest.raises(ValueError, match="unknown role"):
        load_pipeline(write_cfg(tmp_path, """
[[agents]]
name = "x"
role = "manager"
""", "e.toml"))


def test_done_when_blocks_without_verification(git_repo: Path):
    res = run_task("t", str(git_repo), RunConfig())
    assert res.outcome == "FAILED"
    assert "verification" in res.error.lower()


def test_missing_required_tool_fails_step(git_repo: Path, tmp_path: Path):
    cfg_path = write_cfg(tmp_path, """
[[agents]]
name = "planner"
role = "planner"

[[agents]]
name = "coder"
role = "coder"
tools = ["read"]

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "implement"
uses = "agent.coder"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""")
    roles = Roles(plan=lambda ctx: Plan(summary="s"),
                  code=lambda ctx, p, fb: CodeChange(summary="c", changed_files=[]))
    res = run_orchestration("t", str(git_repo), RunConfig(), roles=roles,
                            pipeline=load_pipeline(cfg_path))
    assert res.outcome == "FAILED"
    assert "lacks required tool" in res.error


def test_reviewer_mutation_grant_warns(git_repo: Path, tmp_path: Path):
    cfg_path = write_cfg(tmp_path, MIN_AGENTS + """
[[agents]]
name = "reviewer"
role = "reviewer"
tools = ["read", "write"]

[[steps]]
name = "plan"
uses = "agent.planner"

[done_when]
plan = false
tests_passed = false
approved = false
committed = false
""")
    roles = Roles(plan=lambda ctx: Plan(summary="s"))
    res = run_orchestration("t", str(git_repo), RunConfig(), roles=roles,
                            pipeline=load_pipeline(cfg_path))
    assert res.outcome == "DONE", res.error
    assert any("reviewer" in w and "mutation" in w for w in res.warnings)


def test_validate_config_cli(tmp_path: Path, capsys):
    good = write_cfg(tmp_path, MIN_AGENTS + """
[[steps]]
name = "plan"
uses = "agent.planner"
""", "good.toml")
    assert cli_main(["validate-config", good]) == 0
    bad = write_cfg(tmp_path, "[[agents]]\nname = 'x'\nrole = 'manager'\n", "bad.toml")
    assert cli_main(["validate-config", bad]) == 1
    assert "invalid" in capsys.readouterr().err.lower()


def test_tester_without_argv_fails_actionable(git_repo: Path, tmp_path: Path):
    cfg_path = write_cfg(tmp_path, MIN_AGENTS + """
[[agents]]
name = "checker"
role = "tester"

[[steps]]
name = "plan"
uses = "agent.planner"

[[steps]]
name = "check"
uses = "agent.checker"

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
""")
    roles = Roles(plan=lambda ctx: Plan(summary="s"))
    res = run_orchestration("t", str(git_repo), RunConfig(), roles=roles,
                            pipeline=load_pipeline(cfg_path))
    assert res.outcome == "FAILED"
    assert "declares no `argv`" in res.error
    assert "pipeline TOML" in res.error


def test_verify_command_step_satisfies_done(git_repo: Path, tmp_path: Path):
    cfg_path = write_cfg(tmp_path, """
[[agents]]
name = "lint"
role = "tester"

[[steps]]
name = "gates"
uses = "command"
argv = ["true"]
verify = true

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
""")
    res = run_orchestration("t", str(git_repo), RunConfig(), pipeline=load_pipeline(cfg_path))
    assert res.outcome == "DONE", res.error
    assert res.phase_history == ["command", "done"]


def test_legacy_stored_request_ignores_verify_keys(git_repo: Path, tmp_path: Path):
    import time as _time

    from dev_swarm.executor import Executor
    from dev_swarm.store import RunStore
    from tests.helpers import verify_pipeline_path

    store = RunStore(tmp_path / "legacy.db")
    ex = Executor(store, pipeline=load_pipeline(verify_pipeline_path(tmp_path, "true")))
    try:
        run_id = ex.submit("legacy task", str(git_repo), RunConfig(),
                           request={"task": "legacy task", "workspace_dir": str(git_repo),
                                    "verify_commands": [["rm", "-rf", "/"]],
                                    "max_iterations": 3})
        deadline = _time.time() + 60
        row = None
        while _time.time() < deadline:
            row = store.get_run(run_id)
            if row and row["outcome"] != "RUNNING":
                break
            _time.sleep(0.3)
        assert row and row["outcome"] == "DONE", row  # legacy keys ignored, TOML verification used
    finally:
        ex.shutdown()
