"""A downloadable debug report for local testing: one JSON file with everything needed to
understand a test run, instead of screenshots. Registered only when APP_ENV=local.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter

from app.actions.desk import ActionDesk
from app.core.config import Settings
from app.core.logging import RECENT_LOGS
from app.erp.gateway import ErpGateway
from app.incidents.desk import IncidentDesk
from app.knowledge.log import KnowledgeLog
from app.knowledge.search import KnowledgeSearch
from app.voice.latency import LatencyRecorder


class DebugController:
    def __init__(
        self,
        settings: Settings,
        desk: ActionDesk,
        incidents: IncidentDesk,
        knowledge_log: KnowledgeLog,
        knowledge: KnowledgeSearch,
        recorder: LatencyRecorder,
        erp: ErpGateway,
    ) -> None:
        self._settings = settings
        self._desk = desk
        self._incidents = incidents
        self._knowledge_log = knowledge_log
        self._knowledge = knowledge
        self._recorder = recorder
        self._erp = erp
        self.router = APIRouter(prefix="/api/debug", tags=["debug"])
        self.router.add_api_route("/report", self.report, methods=["GET"])

    async def report(self) -> dict:
        s = self._settings
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "setup": {
                "env": s.app_env,
                "live_model": f"{s.live_model} @ {s.live_model_location}",
                "text_model": f"{s.text_model} @ {s.text_model_location}",
                "languages": s.live_languages,
                "vad_silence_ms": s.live_vad_silence_ms,
                "erp": type(self._erp).__name__,
                "knowledge": self._knowledge.backend,
                "plant_rules": s.plant_rules.model_dump(),
            },
            "latency": self._recorder.summary().model_dump(mode="json"),
            "actions": [a.model_dump(mode="json") for a in await self._desk.recent(100)],
            "incidents": [i.model_dump(mode="json") for i in await self._incidents.recent(20)],
            "knowledge": [e.model_dump(mode="json") for e in self._knowledge_log.recent()],
            "logs": RECENT_LOGS.records(),
        }
