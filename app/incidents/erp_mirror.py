from __future__ import annotations
import asyncio
import logging
from html import escape

import httpx

from app.erp.gateway import ErpError, ErpGateway
from app.incidents.repository import IncidentRepository
from app.models.incidents import Incident, IncidentStatus, NonConformanceRecord

logger = logging.getLogger("floorvox.incidents")

STATUS_LABELS = {
    IncidentStatus.REPORTED: "Reported",
    IncidentStatus.ON_HOLD: "On hold",
    IncidentStatus.INVESTIGATING: "Investigating",
    IncidentStatus.ACTION_APPROVED: "Fix approved",
    IncidentStatus.VERIFYING: "Verifying",
    IncidentStatus.REOPENED: "Reopened",
    IncidentStatus.CLOSED: "Closed",
    IncidentStatus.CANCELLED: "Cancelled",
}

class NonConformanceMirror:
    def __init__(self, erp: ErpGateway, repository: IncidentRepository) -> None:
        self._erp = erp
        self._repo = repository
        self._dirty: set[str] = set()
        self._running: dict[str, asyncio.Task] = {}
    
    def schedule(self, incident_id: str) -> None:
        """Marks the incident as changed. One sync per incident runs at a time and always copies
        the latest state, so a burst of changes becomes one or two ERP writes."""
        self._dirty.add(incident_id)
        if incident_id not in self._running:
            task = asyncio.create_task(self._drain_one(incident_id))
            self._running[incident_id] = task
            task.add_done_callback(lambda _: self._running.pop(incident_id, None))
    
    async def drain(self) -> None:
        """Waits for every pending copy (tests, and shutdown)."""
        while self._running:
            await asyncio.gather(*list(self._running.values()), return_exceptions=True)
    
    async def _drain_one(self, incident_id: str) -> None:
        while incident_id in self._dirty:
            self._dirty.discard(incident_id)
            await self._sync(incident_id)
    
    async def _sync(self, incident_id: str) -> None:
        incident = await self._repo.get(incident_id)
        if incident is None:
            return
        existing = incident.erp_ref.name if incident.erp_ref else None
        try:
            ref = await self._erp.record_non_conformance(self.render(incident), existing)
        except (ErpError, httpx.HTTPError) as exc:
            logger.warning(
                "non_conformance_failed",
                extra={"fields": {"incident_id": incident_id, "error": str(exc)}},
            )
            await self._repo.set_erp_link(incident_id, incident.erp_ref, str(exc) or "no answer")
            return
        await self._repo.set_erp_link(incident_id, ref, None)
        logger.info(
            "non_conformance",
            extra={"fields": {"incident_id": incident_id, "erp": ref.name}},
        )
    
    @staticmethod
    def render(incident: Incident) -> NonConformanceRecord:
        e = escape
        facts = [
            ("Machine", incident.machine),
            ("Batch", incident.batch or "-"),
            ("Defect", incident.defect),
            ("FloorVox status", STATUS_LABELS[incident.status]),
            ("Reopened", f"{incident.reopen_count} time(s)"),
        ]
        if incident.escalated:
            facts.append(("Escalated", "to the plant lead"))
        timeline = "".join(
            f"<li>{t.at:%d %b %H:%M} UTC · <b>{e(STATUS_LABELS[t.status])}</b> · {e(t.note)}"
            + (f" ({e(t.by)})" if t.by else "")
            + "</li>"
            for t in incident.timeline
        )
        details = (
            "<p>Recorded by FloorVox from the supervisor's confirmed voice reports.</p><ul>"
            + "".join(f"<li><b>{k}:</b> {e(v)}</li>" for k, v in facts)
            + f"</ul><p><b>Timeline</b></p><ol>{timeline}</ol>"
        )
        fixes = []
        for fix in incident.fixes:
            if fix.result is None:
                outcome = "waiting for the trial"
            else:
                verdict = "passed" if fix.result.passed else "failed"
                outcome = (
                    f"{verdict}: {fix.result.defective} of {fix.result.trial_pieces} defective"
                )
            fixes.append(
                f"<li><b>{e(fix.id)}</b> {e(fix.description)}. Success criteria: "
                f"{e(fix.criteria.describe())}. Result: {e(outcome)}.</li>"
            )
        corrective = f"<ol>{''.join(fixes)}</ol>" if fixes else "<p>No fix agreed yet.</p>"
        return NonConformanceRecord(
            subject=f"{incident.id}: {incident.defect} on {incident.machine}",
            details=details,
            corrective_action=corrective,
            resolved=incident.status == IncidentStatus.CLOSED,
            cancelled=incident.status == IncidentStatus.CANCELLED,
        )