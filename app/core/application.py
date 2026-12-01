from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.health import HealthController
from app.core.config import Settings
from app.core.logging import LoggingConfigurator

logger = logging.getLogger("floorvox")

class FloorVoxApplication:
    
    WEB_DIR = Path(__file__).resolve().parents[2] / "web"
    
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        LoggingConfigurator(settings).configure()
        self._controllers = [HealthController(settings)]
    
    @asynccontextmanager
    async def _lifespan(self, _: FastAPI):
        logger.info(
            "FloorVox starting",
            extra={
                "fields": {
                    "env": self._settings.app_env,
                    "model_location": self._settings.google_cloud_location,
                }
            },
        )
        yield
        logger.info("FloorVox stopped")
    
    def build(self) -> FastAPI:
        app = FastAPI(title="FloorVox", version="0.1.0", lifespan=self._lifespan)
        for controller in self._controllers:
            app.include_router(controller.router)
        # Mounted last so API routes take precedence over static files.
        app.mount("/", StaticFiles(directory=self.WEB_DIR, html=True), name="web")
        return app