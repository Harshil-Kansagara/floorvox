import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.factory import ActionLedgerFactory
from app.actions.ledger import ActionLedger
from app.agents.floor_agent import FloorAgentFactory
from app.agents.plant_head_remote import RemotePlantHeadAgent
from app.api.actions import ActionsController
from app.api.debug import DebugController
from app.api.health import HealthController
from app.api.incidents import IncidentsController
from app.api.knowledge import KnowledgeController
from app.api.plant_head import PlantHeadController
from app.api.plant_rules import PlantRulesController
from app.api.reports import ReportsController
from app.api.voice import MetricsController, VoiceController
from app.core.config import Settings
from app.core.logging import LoggingConfigurator
from app.erp.factory import ErpGatewayFactory
from app.erp.gateway import ErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.erp_mirror import NonConformanceMirror
from app.incidents.factory import IncidentRepositoryFactory
from app.incidents.repository import IncidentRepository
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.diagnosis import (
    CauseRanker,
    DiagnosisService,
    GeminiCauseRanker,
    UnavailableCauseRanker,
)
from app.knowledge.factory import KnowledgeSearchFactory
from app.knowledge.log import KnowledgeLog
from app.knowledge.safety import SafetyBriefing
from app.policy.consent import ConsentTracker
from app.policy.engine import PolicyEngine
from app.reports.figures import PlantFigures
from app.reports.shift_summary import (
    GeminiShiftWriter,
    ShiftSummaryService,
    ShiftWriter,
    TemplateShiftWriter,
)
from app.tools.knowledge_toolkit import KnowledgeToolkit
from app.tools.monitor import ToolCallMonitor
from app.tools.plant_toolkit import PlantToolkit
from app.tools.report_toolkit import ReportToolkit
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
        cause_ranker: CauseRanker | None = None,
        shift_writer: ShiftWriter | None = None,
        plant_head: RemotePlantHeadAgent | None = None,
    ) -> None:
        self._settings = settings
        LoggingConfigurator(settings).configure()
        self.erp = erp or ErpGatewayFactory(settings).build()
        events, consent = ActionEvents(), ConsentTracker()
        incident_repository = incident_repository or IncidentRepositoryFactory(settings).build()
        self.incidents = IncidentDesk(
            incident_repository, mirror=NonConformanceMirror(self.erp, incident_repository)
        )
        ledger = ledger or ActionLedgerFactory(settings).build()
        self.desk = ActionDesk(
            self.erp,
            ledger,
            PolicyEngine(settings.plant_rules),
            events,
            incidents=self.incidents,
            timezone=settings.plant_tz,
        )
        corpus = KnowledgeCorpus.from_folder()
        safety = SafetyBriefing(corpus, self.incidents)
        toolkit = PlantToolkit(
            self.desk,
            self.erp,
            consent,
            self.incidents,
            before_work=safety.before_work,
            heard_wait_s=2.0,  # the report's transcript can land just after the tool call
        )
        self.knowledge = KnowledgeSearchFactory(settings, corpus).build()
        self.knowledge_log = KnowledgeLog()
        knowledge_tools = KnowledgeToolkit(
            self.knowledge,
            DiagnosisService(
                self.knowledge,
                corpus,
                self.incidents,
                cause_ranker or self._cause_ranker(settings),
            ),
            self.incidents,
            self.knowledge_log,
            safety=safety,
        )
        figures = PlantFigures(ledger, self.incidents, settings.plant_tz)
        summaries = ShiftSummaryService(figures, shift_writer or self._shift_writer(settings))
        report_tools = ReportToolkit(summaries)
        recorder = LatencyRecorder()
        runner = live_runner or AdkLiveRunner(
            FloorAgentFactory(
                settings,
                toolkit.tools() + knowledge_tools.tools() + report_tools.tools(),
                monitor=ToolCallMonitor(trace_sink=self.desk.add_trace),
            ).build(),
            LiveRunConfigFactory(settings),
        )
        self._controllers = [
            HealthController(settings, self.erp),
            VoiceController(runner, recorder, consent, events, on_open=self.knowledge.warm_up),
            MetricsController(recorder),
            ActionsController(self.desk, settle=self.incidents.settle),
            IncidentsController(self.incidents),
            PlantRulesController(settings.plant_rules),
            KnowledgeController(self.knowledge_log, self.knowledge),
            ReportsController(figures, summaries),
            PlantHeadController(plant_head or RemotePlantHeadAgent.from_settings(settings)),
        ]
        if settings.debug_report:  # local testing only: never registered on Cloud Run
            self._controllers.append(
                DebugController(
                    settings,
                    self.desk,
                    self.incidents,
                    self.knowledge_log,
                    self.knowledge,
                    recorder,
                    self.erp,
                )
            )

    @staticmethod
    def _cause_ranker(settings: Settings) -> CauseRanker:
        if settings.google_cloud_project and settings.app_env != "test":
            return GeminiCauseRanker.from_settings(settings)
        return UnavailableCauseRanker()

    @staticmethod
    def _shift_writer(settings: Settings) -> ShiftWriter:
        if settings.google_cloud_project and settings.app_env != "test":
            return GeminiShiftWriter.from_settings(settings)
        return TemplateShiftWriter()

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
                    "knowledge": self.knowledge.backend,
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
        # Browsers expect the PWA manifest as JSON; Python does not know the extension.
        mimetypes.add_type("application/manifest+json", ".webmanifest")
        app.mount("/", StaticFiles(directory=self.WEB_DIR, html=True), name="web")
        return app
