import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.factory import ActionLedgerFactory
from app.actions.ledger import ActionLedger
from app.agents.floor_agent import FloorAgentFactory
from app.api.actions import ActionsController
from app.api.health import HealthController
from app.api.incidents import IncidentsController
from app.api.plant_rules import PlantRulesController
from app.api.voice import MetricsController, VoiceController
from app.core.config import Settings
from app.core.logging import LoggingConfigurator
from app.erp.factory import ErpGatewayFactory
from app.erp.gateway import ErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.erp_mirror import NonConformanceMirror
from app.incidents.factory import IncidentRepositoryFactory
from app.incidents.repository import IncidentRepository
from app.policy.consent import ConsentTracker
from app.policy.engine import PolicyEngine
from app.tools.plant_toolkit import PlantToolkit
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
        ledger: ActionLedger | None = None,
        incident_repository: IncidentRepository | None = None,
    ) -> None:
        self._settings = settings
        LoggingConfigurator(settings).configure()
        self.erp = erp or ErpGatewayFactory(settings).build()
        events, consent = ActionEvents(), ConsentTracker()
        incident_repository = incident_repository or IncidentRepositoryFactory(settings).build()
        self.incidents = IncidentDesk(
            incident_repository, mirror=NonConformanceMirror(self.erp, incident_repository)
        )
        self.desk = ActionDesk(
            self.erp,
            ledger or ActionLedgerFactory(settings).build(),
            PolicyEngine(settings.plant_rules),
            events,
            incidents=self.incidents,
        )
        toolkit = PlantToolkit(self.desk, self.erp, consent, self.incidents)
        recorder = LatencyRecorder()
        runner = live_runner or AdkLiveRunner(
            FloorAgentFactory(settings, toolkit.tools()).build(), LiveRunConfigFactory(settings)
        )
        self._controllers = [
            HealthController(settings, self.erp),
            VoiceController(runner, recorder, consent, events),
            MetricsController(recorder),
            ActionsController(self.desk),
            IncidentsController(self.incidents),
            PlantRulesController(settings.plant_rules),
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
