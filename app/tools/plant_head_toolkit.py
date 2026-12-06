"""Read-only tools for the plant head's agent in Gemini Enterprise.

The plant head asks about the plant from the Gemini Enterprise app: what keeps failing, what
fixed it, how the quality loop is doing, what happened this shift. Every answer comes from the
same data the voice assistant writes (Firestore action log and incidents, Agent Search over the
plant's SOPs), and nothing here changes the plant: writes stay on the shop floor, with a spoken
read-back and a supervisor's "haan".

Clients are created on first use, not in __init__: Agent Runtime pickles the agent when it is
deployed, and database and search clients cannot be pickled. The settings travel as plain values
for the same reason, and because Agent Runtime reserves GOOGLE_CLOUD_PROJECT for itself.

Agent Runtime may run each question in a new event loop (stream_query does). Async clients belong
to the loop they were created in, so the connections are made again when the loop changes;
otherwise the second question fails with "Event loop is closed".
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from app.actions.factory import ActionLedgerFactory
from app.core.config import Settings
from app.incidents.desk import IncidentDesk
from app.incidents.factory import IncidentRepositoryFactory
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.factory import KnowledgeSearchFactory
from app.knowledge.learned import LearnedFixes
from app.knowledge.search import KnowledgeSearch
from app.models.incidents import Incident
from app.reports.figures import PlantFigures
from app.reports.shift_summary import TemplateShiftWriter

MAX_INCIDENTS = 200  # read per question; a plant month is far below this
# The settings the tools need where the agent runs.
RUNTIME_FIELDS = (
    "app_env",
    "google_cloud_project",
    "firestore_database",
    "agent_search_location",
    "agent_search_engine",
    "plant_timezone",
)


class PlantHeadToolkit:
    def __init__(self, settings: Settings) -> None:
        self._values = {name: getattr(settings, name) for name in RUNTIME_FIELDS}
        self._incidents: IncidentDesk | None = None
        self._figures: PlantFigures | None = None
        self._search: KnowledgeSearch | None = None
        self._learned: LearnedFixes | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def tools(self) -> list:
        return [
            self.search_plant_documents,
            self.incident_history,
            self.quality_loop_numbers,
            self.shift_report,
        ]

    async def search_plant_documents(self, question: str) -> dict:
        """Searches the plant's SOPs, machine cards and fixes that worked before.

        Args:
            question: The question in English, e.g. "lockout steps before bearing change".
        """
        self._connect()
        hits = await self._search.search(question, 4)
        learned = await self._learned.search(question, 2)
        passages = [
            {
                "cite": h.passage.id,
                "title": h.passage.title,
                "heading": h.passage.heading,
                "text": h.passage.text,
                "safety": h.passage.safety,
            }
            for h in [*learned, *hits]
        ]
        if not passages:
            return {"found": False, "message": "No plant document covers this. Say so."}
        return {
            "found": True,
            "passages": passages,
            "instruction": "Answer only from these passages and cite each one you use by its "
            "'cite' ID. Quote passages with safety=true word for word.",
        }

    async def incident_history(self, machine: str = "", defect: str = "", days: int = 30) -> dict:
        """Incidents on the shop floor: what was rejected, which fixes were tried, which one
        passed its trial, and how long the incident took to close.

        Args:
            machine: Machine ID such as "CNC-3", or empty for all machines.
            defect: Defect such as "chatter marks", or empty for all defects.
            days: How many days back to look (default 30).
        """
        self._connect()
        since = datetime.now(UTC) - timedelta(days=max(days, 1))
        incidents = [
            i
            for i in await self._incidents.recent(MAX_INCIDENTS)
            if i.opened_at >= since
            and (not machine or i.machine.casefold() == machine.casefold())
            and (not defect or defect.casefold() in i.defect.casefold())
        ]
        return {
            "count": len(incidents),
            "incidents": [_incident_row(i) for i in incidents],
            "instruction": "Cite incidents by their ID (INC-...). Most recent first.",
        }

    async def quality_loop_numbers(self, days: int = 7) -> dict:
        """The closed-loop numbers: incidents closed and open, first-time fix rate, median time
        from rejection to verified fix, pieces held in quarantine instead of shipped.

        Args:
            days: How many days back (default 7).
        """
        self._connect()
        outcomes = await self._figures.outcomes(datetime.now(UTC), max(days, 1))
        return outcomes.model_dump(mode="json") | {
            "instruction": "Give the numbers as they are; first_time_fix_rate is a fraction "
            "(0.5 = 50%). Do not estimate anything that is null."
        }

    async def shift_report(self) -> dict:
        """What happened in the current shift so far: rejections by defect, holds, releases,
        incidents opened and closed, fixes that passed, purchases waiting for approval."""
        self._connect()
        figures = await self._figures.shift(datetime.now(UTC))
        texts = await TemplateShiftWriter().write(figures)
        return {
            "figures": figures.model_dump(mode="json"),
            "english": texts.english,
            "gujarati": texts.gujarati,
            "instruction": "Use these figures only; keep every number as given.",
        }

    def _connect(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if self._incidents is not None and loop is self._loop:
            return
        self._loop = loop
        settings = Settings(_env_file=None, **self._values)
        self._incidents = IncidentDesk(IncidentRepositoryFactory(settings).build())
        self._figures = PlantFigures(
            ActionLedgerFactory(settings).build(), self._incidents, settings.plant_tz
        )
        self._search = KnowledgeSearchFactory(settings, KnowledgeCorpus.from_folder()).build()
        self._learned = LearnedFixes(self._incidents)


def _incident_row(incident: Incident) -> dict:
    minutes = (
        round((incident.closed_at - incident.opened_at).total_seconds() / 60, 1)
        if incident.closed_at
        else None
    )
    return {
        "id": incident.id,
        "machine": incident.machine,
        "batch": incident.batch,
        "defect": incident.defect,
        "status": incident.status.value,
        "opened_at": incident.opened_at.isoformat(),
        "minutes_to_close": minutes,
        "reopened": incident.reopen_count,
        "escalated": incident.escalated,
        "fixes": [
            {
                "fix": f.description,
                "criteria": f.criteria.describe(),
                "result": None
                if f.result is None
                else ("passed" if f.result.passed else "failed")
                + f" ({f.result.defective} of {f.result.trial_pieces} defective)",
            }
            for f in incident.fixes
        ],
    }
