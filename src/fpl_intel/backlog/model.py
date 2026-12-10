"""Pydantic models and enums for the backlog dashboard (contract: docs/contracts/backlog.md §2)."""

from __future__ import annotations

import re
from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator


class PhaseStatus(StrEnum):
    NOT_STARTED = "not-started"
    IN_PROGRESS = "in-progress"
    GATE_REACHED = "gate-reached"
    DONE = "done"


class TaskStatus(StrEnum):
    PLANNED = "planned"
    DONE = "done"


class ItemStatus(StrEnum):
    PROPOSED = "proposed"
    PLANNED = "planned"
    IN_PROGRESS = "in-progress"
    DONE = "done"
    DROPPED = "dropped"


class ItemType(StrEnum):
    FEATURE = "feature"
    BUG = "bug"
    TECH_DEBT = "tech-debt"
    RESEARCH = "research"
    DESIGN = "design"
    OPS = "ops"
    DECISION = "decision"


class Priority(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


# Agent names recognised as task / item owners (contract §3.2), plus the human owner.
AGENT_ROLES = (
    "backend-engineer",
    "quant-researcher",
    "frontend-engineer",
    "qa-reviewer",
    "ops-runner",
    "data-scout",
    "tech-lead",
    "owner",
)

PHASE_RE = re.compile(r"^(\d+|unscheduled)$")
ID_RE = re.compile(r"^BL-\d{3,}$")


class Phase(BaseModel):
    number: int
    title: str
    weeks: str | None = None
    status: PhaseStatus = PhaseStatus.NOT_STARTED
    scope: list[str] = Field(default_factory=list)
    gate: list[str] = Field(default_factory=list)
    owners: str | None = None
    gate_date: date | None = None


class Task(BaseModel):
    phase: int
    id: str
    title: str
    owner: str | None = None
    status: TaskStatus = TaskStatus.PLANNED
    merged_on: date | None = None
    evidence: str | None = None


class ProgressEntry(BaseModel):
    date: date
    scope: str
    phase: int | None = None
    title: str
    task_ids: list[str] = Field(default_factory=list)
    merged: bool = False
    gate: str | None = None


class ResearchItem(BaseModel):
    rank: int | None = None
    id: str | None = None
    hypothesis: str
    effort: str
    status: str


class BacklogItem(BaseModel):
    id: str
    title: str
    status: ItemStatus
    type: ItemType
    priority: Priority
    phase: str
    owner: str
    added: date
    source: str | None = None
    description: str = ""

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError(f"item id must look like BL-007, got {v!r}")
        return v

    @field_validator("phase")
    @classmethod
    def _phase(cls, v: str) -> str:
        if not PHASE_RE.match(v):
            raise ValueError(f"phase must be a number or 'unscheduled', got {v!r}")
        return v


class Board(BaseModel):
    phases: list[Phase]
    tasks: list[Task]
    progress: list[ProgressEntry]
    research: list[ResearchItem]
    items: list[BacklogItem]
    backlog_sha256: str
    loaded_at: datetime
    warnings: list[str] = Field(default_factory=list)
