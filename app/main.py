"""FloorVox entry point: one FastAPI service for the API, voice WebSocket and PWA."""

import uvicorn

from app.core.application import FloorVoxApplication
from app.core.config import get_settings

app = FloorVoxApplication(get_settings()).build()

def run() -> None:
    settings = get_settings()
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.port, reload=not settings.is_cloud)