from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.agents.floor_agent import FloorAgentFactory
from app.api.health import HealthController
from app.api.voice import MetricsController, VoiceController
from app.core.config import Settings
from app.core.logging import LoggingConfigurator
from app.erp.factory import ErpGatewayFactory
from app.erp.gateway import ErpGateway
from app.voice.latency import LatencyRecorder
from app.voice.live_config import LiveRunConfigFactory
from app.voice.runner import AdkLiveRunner, LiveAgentRunner

logger = logging.getLogger("floorvox")


class FloorVoxApplication:
    """Composition root: creates the services once and hands them to every controller."""

    WEB_DIR = Path(__file__).resolve().parents[2] / "web"

    def __init__(
        self,
        settings: Settings,
        live_runner: LiveAgentRunner | None = None,
        erp: ErpGateway | None = None,
    ) -> None:
        self._settings = settings
        LoggingConfigurator(settings).configure()
        self.erp = erp or ErpGatewayFactory(settings).build()
        recorder = LatencyRecorder()
        runner = live_runner or AdkLiveRunner(
            FloorAgentFactory(settings).build(), LiveRunConfigFactory(settings)
        )
        self._controllers = [
            HealthController(settings, self.erp),
            VoiceController(runner, recorder),
            MetricsController(recorder),
        ]

    @asynccontextmanager
    async def _lifespan(self, _: FastAPI):
        s = self._settings
        logger.info(
            "FloorVox starting",
            extra={
                "fields": {
                    "env": s.app_env,
                    "live_model": s.live_model,
                    "live_location": s.live_model_location,
                    "text_model": s.text_model,
                    "text_location": s.text_model_location,
                    "vad_silence_ms": s.live_vad_silence_ms,
                    "languages": s.live_languages,
                    "erp": type(self.erp).__name__,
                }
            },
        )
        yield
        if hasattr(self.erp, "aclose"):
            await self.erp.aclose()
        logger.info("FloorVox stopped")

    def build(self) -> FastAPI:
        app = FastAPI(title="FloorVox", version="0.2.0", lifespan=self._lifespan)
        for controller in self._controllers:
            app.include_router(controller.router)
        # Mounted last so API and WebSocket routes take precedence over static files.
        app.mount("/", StaticFiles(directory=self.WEB_DIR, html=True), name="web")
        return app
