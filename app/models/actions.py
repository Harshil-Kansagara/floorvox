from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.models.erp import ErpDocRef


class ActionKind(StrEnum):
    REJECTION = "rejection"
    HOLD = "hold"
    PURCHASE = "purchase"
    WORK_ORDER = "work_order"
    VERIFICATION = "verification"
    RELEASE = "release"

class ActionStatus(StrEnum):
    PROPOSED = "proposed"
    NEEDS_APPROVAL = "needs_approval"
    COMMITTED = "committed"
    DISCARDED = "discarded"
    REJECTED = "rejected"
    UNDONE = "undone"
    FAILED = "failed"

    @property
    def open(self) -> bool:
        return self in (ActionStatus.PROPOSED, ActionStatus.NEEDS_APPROVAL)

class Action(BaseModel):
    id: str
    kind: ActionKind
    status: ActionStatus = ActionStatus.PROPOSED
    title: str
    read_back: str
    machine: str | None = None
    batch: str | None = None
    item_code: str | None = None
    quantity: float | None = None
    reason: str = ""
    value_inr: float | None = None
    policy_notes: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    erp_refs: list[ErpDocRef] = Field(default_factory=list)
    previous_machine_status: str | None = None
    session_id: str | None = None
    incident_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    proposed_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    consent: str | None = None
    undo_until: datetime | None = None
    error: str | None = None

class ActionDecision(BaseModel):
    """Body of a decision made on a screen (tap on the card, or the plant lead's console)."""

    by: str = "supervisor (tap)"

class ProposalResult(BaseModel):
    """What the agent gets back from a proposing tool."""
    
    ok: bool
    message: str
    action: Action | None = None