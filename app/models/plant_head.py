from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

class PlantHeadQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=500)

class ToolUse(BaseModel):
    """One tool the agent called to answer, shown on the console so the answer can be traced."""

    name: str
    args: dict[str, Any] = Field(default_factory=dict)

class PlantHeadAnswer(BaseModel):
    question: str
    answer: str
    tools: list[ToolUse] = Field(default_factory=list)
    seconds: float

class PlantHeadStatus(BaseModel):
    available: bool
    location: str = ""
