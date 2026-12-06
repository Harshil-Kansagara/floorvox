from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_serializer


def _whole(value: float) -> float | int:
    return int(value) if float(value).is_integer() else value


class DefectCount(BaseModel):
    defect: str
    pieces: float
    reports: int

    @field_serializer("pieces")
    def _pieces(self, value: float) -> float | int:
        return _whole(value)


class ShiftFigures(BaseModel):
    shift: str
    start: datetime
    end: datetime
    rejected_pieces: float = 0
    rejections: list[DefectCount] = Field(default_factory=list)
    holds: int = 0
    pieces_held: float = 0
    releases: int = 0
    incidents_opened: int = 0
    incidents_closed: int = 0
    still_open: list[str] = Field(default_factory=list)
    fixes_verified: list[str] = Field(default_factory=list)
    fixes_failed: int = 0
    purchases: list[str] = Field(default_factory=list)
    waiting_approval: int = 0
    undone: int = 0

    @field_serializer("rejected_pieces", "pieces_held")
    def _pieces(self, value: float) -> float | int:
        return _whole(value)


class ShiftTexts(BaseModel):
    """What the writer returns (Gemini structured output)."""

    english: str
    gujarati: str


class ShiftSummary(BaseModel):
    figures: ShiftFigures
    english: str
    gujarati: str
    written_by: Literal["gemini", "template"]


class Outcomes(BaseModel):
    """The closed-loop numbers on the console."""

    since: datetime
    incidents_closed: int = 0
    incidents_open: int = 0
    first_time_fix_rate: float | None = None
    median_minutes_to_close: float | None = None
    pieces_contained: float = 0
    reopened: int = 0
    escalated: int = 0
