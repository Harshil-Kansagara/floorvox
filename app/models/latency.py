from pydantic import BaseModel


class TurnLatency(BaseModel):
    """Time from the supervisor;s end of speech to the first audio of FloorVox's reply."""
    
    ms: int
    source: str # "vad" (Gemini voice activity), "energy" (loudness fallback) or "text"
    vad_wait_ms: int | None = None # How long Gemini waited after the speech ended before deciding the turn was over.
    
class LatencySummary(BaseModel):
    count: int
    last_ms: int | None
    p50_ms: int | None
    p95_ms: int | None
    sources: dict[str, int]