"""Typed contracts for runs and agent phases."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class Phase(str, Enum):
    PLAN = "plan"
    IMPLEMENT = "implement"
    TEST = "test"
    REVIEW = "review"
    INTEGRATE = "integrate"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskInput(BaseModel):
    description: str = Field(min_length=1)
    workspace_dir: str = Field(min_length=1)


class RunConfig(BaseModel):
    """Operator-controlled knobs. Push defaults to OFF (safe-by-default)."""

    max_iterations: int = 3
    max_tokens: int = 0  # 0 = unlimited; cumulative known usage stops the run
    command_timeout: float = 120.0
    allow_push: bool = False
    open_pr: bool = False
    worktree: bool = False
    base_branch: str = ""
    model: str | None = None  # pydantic-ai model string, e.g. "openai:gpt-4o-mini" or "openai-codex:..."
    store_dir: str = ".dev_swarm_runs"


class Plan(BaseModel):
    summary: str
    steps: list[str] = Field(default_factory=list)
    files_to_touch: list[str] = Field(default_factory=list)
    verify_plan: list[str] = Field(default_factory=list)


class CodeChange(BaseModel):
    summary: str
    changed_files: list[str] = Field(default_factory=list)


class TestReport(BaseModel):
    passed: bool
    incomplete: bool = False
    command: str = ""
    exit_code: int | None = None
    output_tail: str = ""
    error: str = ""


class ReviewVerdict(BaseModel):
    approved: bool
    comments: str = ""
    requested_changes: list[str] = Field(default_factory=list)


class IntegrationResult(BaseModel):
    committed: bool = False
    branch: str = ""
    commit: str = ""
    pushed: bool = False
    pr_url: str = ""
    error: str = ""


class RunResult(BaseModel):
    run_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    outcome: Literal["DONE", "FAILED", "CANCELLED"] = "FAILED"
    phase: Phase = Phase.FAILED
    iterations: int = 0
    task: str = ""
    workspace_dir: str = ""
    phase_history: list[str] = Field(default_factory=list)
    plan: Plan | None = None
    test_report: TestReport | None = None
    review: ReviewVerdict | None = None
    integration: IntegrationResult | None = None
    error: str = ""
    warnings: list[str] = Field(default_factory=list)
    pipeline_source: str = ""
    finished_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
