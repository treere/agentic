"""Shared fixtures: build verifying pipelines (verification lives in TOML)."""

from __future__ import annotations

import json
from pathlib import Path

from dev_swarm.config import PipelineConfig, load_pipeline


def verify_pipeline(tmp_path: Path, *argv: str, name: str = "verify.toml",
                    agent: str = "verifier") -> PipelineConfig:
    """A minimal pipeline whose tester step runs *argv* (default: true)."""
    text = f"""[[agents]]
name = "{agent}"
role = "tester"

[[steps]]
name = "verify"
uses = "agent.{agent}"
argv = {json.dumps(list(argv or ["true"]))}

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
"""
    path = tmp_path / name
    path.write_text(text)
    return load_pipeline(path)


def verify_pipeline_path(tmp_path: Path, *argv: str, name: str = "verify.toml") -> str:
    text = f"""[[agents]]
name = "verifier"
role = "tester"

[[steps]]
name = "verify"
uses = "agent.verifier"
argv = {json.dumps(list(argv or ["true"]))}

[done_when]
plan = false
tests_passed = true
approved = false
committed = false
"""
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def default_pipeline_with_verify(tmp_path: Path, *argv: str, name: str = "default_verify.toml") -> str:
    """Full default flow with the tester step given *argv* (for green-path tests)."""
    from importlib import resources

    text = (resources.files("dev_swarm") / "default_pipeline.toml").read_text()
    anchor = 'uses = "agent.tester"\nphase = "test"'
    assert anchor in text, "default pipeline shape changed"
    text = text.replace(anchor, anchor + f"\nargv = {json.dumps(list(argv or ['true']))}", 1)
    path = tmp_path / name
    path.write_text(text)
    return str(path)
