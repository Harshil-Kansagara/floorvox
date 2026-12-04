from __future__ import annotations

from app.incidents.desk import IncidentDesk
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.search import InMemoryKnowledgeSearch
from app.models.incidents import Incident, IncidentStatus
from app.models.knowledge import Passage, PassageKind, SearchHit

LOOKBACK = 200  # most recent incidents considered

def past_fix_from(incident: Incident) -> Passage | None:
    """A closed incident as a citable past fix; None if it did not close on a verified fix."""
    worked = next((f for f in reversed(incident.fixes) if f.result and f.result.passed), None)
    if incident.status != IncidentStatus.CLOSED or worked is None:
        return None
    failed = [
        f"{f.description} (failed: {f.result.defective} of {f.result.trial_pieces} still with "
        f"{incident.defect})"
        for f in incident.fixes
        if f.result is not None and not f.result.passed
    ]
    when = (incident.closed_at or incident.opened_at).strftime("%Y-%m-%d")
    batch = f", batch {incident.batch}" if incident.batch else ""
    text = (
        f"On {when}, {incident.machine}{batch} had {incident.defect}. "
        f"Tried first: {'; '.join(failed) or 'nothing before this fix'}. "
        f"Fix that worked: {worked.description} (passed: {worked.result.defective} of "
        f"{worked.result.trial_pieces} with {incident.defect}). "
        "Recorded by FloorVox from the supervisor's confirmed reports and verified trial."
    )
    return Passage(
        id=incident.id,
        doc_id=incident.id,
        title=f"Past fix {incident.id} (recorded by FloorVox)",
        heading=f"{incident.defect} on {incident.machine}: fixed by {worked.description}",
        text=text,
        kind=PassageKind.PAST_FIX,
        machine=incident.machine,
    )

class LearnedFixes:
    def __init__(self, incidents: IncidentDesk) -> None:
        self._incidents = incidents
    
    async def passages(self) -> list[Passage]:
        closed = await self._incidents.recent(LOOKBACK)
        return [p for p in (past_fix_from(i) for i in closed) if p is not None]

    async def for_incident(self, machine: str, defect: str, limit: int = 2) -> list[Passage]:
        """Same machine and same defect first, newest first."""
        wanted = defect.strip().lower()
        matches = [
            p
            for p in await self.passages()
            if p.machine == machine and wanted and wanted in p.heading.lower()
        ]
        return matches[:limit]

    async def search(self, query: str, limit: int = 1) -> list[SearchHit]:
        passages = await self.passages()
        if not passages:
            return []
        return await InMemoryKnowledgeSearch(KnowledgeCorpus(passages)).search(query, limit)