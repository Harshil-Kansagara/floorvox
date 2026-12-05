from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.models.erp import ErpDocRef


class IncidentStatus(StrEnum):
    REPORTED = "reported"
    ON_HOLD = "on_hold"
    INVESTIGATING = "investigating"
    ACTION_APPROVED = "action_approved"
    VERIFYING = "verifying"
    REOPENED = "reopened"
    CLOSED = "closed"
    CANCELLED = "cancelled"

    @property
    def open(self) -> bool:
        return self not in (IncidentStatus.CLOSED, IncidentStatus.CANCELLED)


class SuccessCriteria(BaseModel):
    """Agreed before the fix, so nobody moves the goalposts after it."""

    trial_pieces: int = 10
    allowed_defects: int = 0
    defect: str = ""
    def describe(self) -> str:
        what = f" with {self.defect}" if self.defect else " defective"
        return f"{self.trial_pieces} trial pieces, at most {self.allowed_defects}{what}"

class TrialResult(BaseModel):
    trial_pieces: int
    defective: int
    passed: bool
    
class TimelineEntry(BaseModel):
    at: datetime
    status: IncidentStatus
    note: str
    by: str | None = None

class Fix(BaseModel):
    """A fix tried on the machine. Lives in FloorVox; links to the ERP documents it uses."""

    id: str
    description: str
    criteria: SuccessCriteria
    approved_at: datetime
    approved_by: str | None = None
    result: TrialResult | None = None

    @model_validator(mode="before")
    @classmethod
    def _accept_step5_records(cls, data: Any) -> Any:
        """Step 5 called the description "fix"."""
        if isinstance(data, dict) and "description" not in data and "fix" in data:
            data = {**data, "description": data["fix"]}
        return data


class Incident(BaseModel):
    id: str
    machine: str
    batch: str | None = None
    defect: str = ""
    status: IncidentStatus = IncidentStatus.REPORTED
    opened_at: datetime
    closed_at: datetime | None = None
    timeline: list[TimelineEntry] = Field(default_factory=list)
    fixes: list[Fix] = Field(default_factory=list)
    action_ids: list[str] = Field(default_factory=list)
    reopen_count: int = 0
    escalated: bool = False
    # Safety passages already read aloud in this incident; later they are only named.
    safety_read: list[str] = Field(default_factory=list)
    # Written only by NonConformanceMirror (ADR 0009); never by IncidentDesk.
    erp_ref: ErpDocRef | None = None  # the Non Conformance in ERPNext
    erp_error: str | None = None  # why the last copy to ERPNext failed, if it did

    @model_validator(mode="before")
    @classmethod
    def _accept_step5_records(cls, data: Any) -> Any:
        """Step 5 stored the fixes as "work_orders" (renamed in 5.1)."""
        if isinstance(data, dict) and "fixes" not in data and "work_orders" in data:
            data = {**data, "fixes": data["work_orders"]}
        return data

    @property
    def current_fix(self) -> Fix | None:
        return self.fixes[-1] if self.fixes else None

class NonConformanceRecord(BaseModel):
    """FloorVox's copy of one incident in ERPNext's Quality module (doctype Non Conformance)."""

    subject: str
    details: str
    corrective_action: str
    resolved: bool
    cancelled: bool = False
