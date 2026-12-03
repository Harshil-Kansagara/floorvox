from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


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
    allowed_defects: int = 10
    defect: str = ""
    
    def describe(self) -> bool:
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

class WorkOrder(BaseModel):
    """A fix tried on the machine. Lives in FloorVox; links to the ERP documents it uses."""    
    id: str
    fix: str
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
    work_orders: list[WorkOrder] = Field(default_factory=list)
    action_ids: list[str] = Field(default_factory=list)
    reopen_count: int = 0
    escalated: bool = False

    @property
    def current_work_order(self) -> WorkOrder | None:
        return self.work_orders[-1] if self.work_orders else None