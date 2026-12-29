"""Typed payloads for structured run events.

Producers build these models; `model_dump(exclude_none=True)` yields the
exact JSON payload persisted in the events table, so downstream consumers
(stats json_extract queries, CLI history, dashboard SSE) see unchanged
keys while field names/types are checked at production time.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class StepEvent(BaseModel):
    step: str
    step_kind: str
    ok: bool
    duration_ms: int
    model: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    fallback: bool | None = None  # heuristic fallback used despite a configured model


class StepStartedEvent(BaseModel):
    step: str
    step_kind: str
    phase: str | None = None
    iteration: int | None = None
    model: str | None = None
    started_at: str
    argv: list[str] | None = None


class ClassifiedEvent(BaseModel):
    task_kind: str
    source: str


class StepSkippedEvent(BaseModel):
    step: str
    when: str
    task_kind: str


class ApprovalEvent(BaseModel):
    step: str
    auto: bool | None = None
    timeout: bool | None = None
    reason: str | None = None


class RetryEvent(BaseModel):
    step: str
    target: str
    feedback: str


class BudgetWarningEvent(BaseModel):
    reason: str


class RiskAssessedEvent(BaseModel):
    risk: str
    reason: str = ""
    signals: list[str] = Field(default_factory=list)
