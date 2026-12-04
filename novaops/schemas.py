"""Typed contracts shared by the server, the retrieval layer and (later) the agent.

Milestone 1 defines only what retrieval and identity need. OnboardingChecklist,
AccessDecision and WebexHandoff arrive with the workflows that return them.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class Status(str, Enum):
    """The one terminal status every run reports, in the typed result and in trace metadata."""

    completed = "completed"
    blocked = "blocked"
    pending = "pending"
    needs_human = "needs_human"
    failed = "failed"


class CallerContext(BaseModel):
    """Who is asking. An application input: never parsed from a message, never model-chosen."""

    employee_id: str
    user_group: str


class EvidenceCitation(BaseModel):
    """Where a piece of evidence came from, precise enough for a reader to open it."""

    source: str = Field(description="Repo-relative path, e.g. documents/policies/equipment_policy.md")
    collection: str
    section: str = Field(default="", description="The `##` heading the chunk came from; empty if none")
    audience: str = Field(default="all", description="`all` or `manager`; absent front matter is `all`")

    def label(self) -> str:
        return f"{self.source} § {self.section}" if self.section else self.source


class EvidenceChunk(BaseModel):
    citation: EvidenceCitation
    text: str
    score: float
