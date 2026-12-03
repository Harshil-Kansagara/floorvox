from __future__ import annotations

from enum import IntEnum, StrEnum

from pydantic import BaseModel


class DocStatus(IntEnum):
    """Frappe's document lifecycle, which is also FloorVox's two-phase commit (ADR 0002)."""

    DRAFT = 0 
    SUBMITTED = 1
    CANCELLED = 2


class MachineStatus(StrEnum):
    """Workstation statuses in ERPNext v16 (read from the live site in Step 3)."""

    PRODUCTION = "Production"
    OFF = "Off"
    IDLE = "Idle"
    PROBLEM = "Problem"
    MAINTENANCE = "Maintenance"
    SETUP = "Setup"


class ErpDocRef(BaseModel):
    """A document FloorVox created in the ERP, e.g. Stock Entry MAT-STE-2026-00012."""

    doctype: str
    name: str
    docstatus: DocStatus = DocStatus.DRAFT


class StockLevel(BaseModel):
    item_code: str
    warehouse: str
    actual_qty: float
    projected_qty: float = 0.0

class ItemInfo(BaseModel):
    code: str
    name: str
    valuation_rate: float = 0.0

class ErpStatus(BaseModel):
    """Connection health shown on the console and at /api/health/erp."""

    connected: bool
    backend: str
    url: str = ""
    user: str = ""
    company: str = ""
    error: str = ""
