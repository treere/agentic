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


TASK_KINDS = ("bugfix", "feature", "refactor", "docs", "chore")

RISK_LEVELS = ("low", "medium", "high")  # ordered low < medium < high


class RunConfig(BaseModel):
    """Operator-controlled knobs. Push defaults to OFF (safe-by-default)."""

    max_iterations: int = Field(default=3, ge=0, le=1000)
    max_tokens: int = Field(default=0, ge=0)  # 0 = unlimited; cumulative known usage stops the run
    tool_calls_limit: int = Field(default=100, ge=0, le=100000)  # per model call; 0 = unlimited
    request_limit: int | None = Field(default=None, ge=1, le=100000)  # model responses per call; None = no cap
    command_timeout: float = Field(default=120.0, gt=0, le=86400.0)
    allow_push: bool = False
    open_pr: bool = False
    worktree: bool = False
    skip_approvals: bool = False  # auto-approve pipeline approval gates (recorded)
    task_kind: Literal["auto", "bugfix", "feature", "refactor", "docs", "chore"] = "auto"
    pipeline_name: str = Field(default="", pattern=r"^([A-Za-z0-9_-]*)$")
    stall_gate_after: int = Field(default=0, ge=0, le=10)  # escalate identical-failure streak to a gate
    base_branch: str = ""
    model: str | None = None  # pydantic-ai model string, e.g. "openai:gpt-4o-mini" or "openai-codex:..."
    # "" = do not write a per-run JSON file (service/library runs use the
    # SQLite store). The CLI `run` command passes its --store-dir explicitly.
    store_dir: str = ""


class Plan(BaseModel):
    summary: str
    kind: Literal["bugfix", "feature", "refactor", "docs", "chore"] = "feature"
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
    risk: Literal["low", "medium", "high"] = "low"
    risk_reason: str = ""
    risk_signals: list[str] = Field(default_factory=list)


class IntegrationResult(BaseModel):
    committed: bool = False
    branch: str = ""
    commit: str = ""
    base_commit: str = ""  # tip the branch started from (for accurate diffs)
    merged: bool = False
    merged_into: str = ""
    merge_commit: str = ""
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
