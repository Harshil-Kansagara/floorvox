from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models.erp import ErpDocRef


class IncidentStatus(StrEnum):
    REPORTED = "reported"
    ON_HOLD = "on_hold"
    INVESTIGATING = "investigating"
    ACTION_APPROVED = "action_approved"
    VERIFYING = "verifying"
    REOPENED = "reopened"
    CLOSED = "closed"

    @property
    def open(self) -> bool:
        return self != IncidentStatus.CLOSED
    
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
    erp_ref: ErpDocRef | None = None
    erp_error: str | None = None

    @property
    def current_fix(self) -> Fix | None:
        return self.fixes[-1] if self.fixes else None

class NonConformanceRecord(BaseModel):
    """FloorVox's copy of one incident in ERPNext's Quality module (doctype Non Conformance)."""

    subject: str
    details: str
    corrective_action: str
    resolved: bool
