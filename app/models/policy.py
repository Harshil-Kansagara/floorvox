from pydantic import BaseModel, Field


class PlantRules(BaseModel):
    """Per-plant limits. Defaults are the demo plant's; a real plant sets its own."""

    reject_rate_hold_threshold: float = 0.05  # above 5% rejected, propose holding batch + machine
    purchase_approval_limit_inr: float = 5_000.0  # purchases above this need the plant lead
    undo_window_s: int = 120  # a committed action can be undone for 2 minutes
    min_trial_pieces: int = 10  # SOP-QA-11 §2: a fix is verified on at least 10 trial pieces


class PolicyResult(BaseModel):
    allowed: bool
    message: str = ""
    notes: list[str] = Field(default_factory=list)
    suggest_hold: bool = False
    requires_approval: bool = False