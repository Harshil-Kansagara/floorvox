from __future__ import annotations
from datetime import datetime
from enum import StrEnum
import re

from pydantic import BaseModel, Field

class PassageKind(StrEnum):
    SOP = "sop"
    PAST_FIX = "past_fix"
    
class Passage(BaseModel):
    """The unit FloorVox searches, cites and quotes."""
    id: str
    doc_id: str
    title: str
    heading: str
    text: str
    kind: PassageKind
    safety: bool = False
    machine: str | None = None

    @property
    def search_id(self) -> str:
        """Document ID in Agent Search, which allows only letters, digits, - and _."""
        return re.sub(r"[^a-z0-9]+", "-", self.id.lower().replace("§", "s")).strip("-")

class SearchHit(BaseModel):
    passage: Passage
    score: float
    
class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

class LikelyCause(BaseModel):
    cause: str = Field(description="The likely cause, in a few words")
    confidence: Confidence
    why: str = Field(description="One sentence: why the cited sources point to this cause")
    citations: list[str] = Field(description="Source IDs exactly as given, e.g. 'SOP-QA-07 §7'")

class RankedCauses(BaseModel):
    """What the text model returns; FloorVox checks every citation before using it."""

    causes: list[LikelyCause]
    
class Diagnosis(BaseModel):
    machine: str
    defect: str
    already_tried: list[str]
    causes: list[LikelyCause]
    safety_steps: list[Passage]
    sources: list[Passage]
    note: str | None = None

class KnowledgeEntry(BaseModel):
    """One answer from plant knowledge, shown on the console with its sources."""

    at: datetime
    kind: str
    asked: str
    backend: str
    ms: int
    sources: list[str]
    summary: str