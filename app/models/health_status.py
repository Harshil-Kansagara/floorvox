from pydantic import BaseModel

class HealthStatus(BaseModel):
    status: str
    service: str
    env: str
    debug: bool = False  # the debug report is available (local only)