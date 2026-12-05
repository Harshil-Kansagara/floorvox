from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from app.incidents.erp_mirror import NonConformanceMirror
from app.incidents.repository import IncidentRepository
from app.incidents.verifier import OutcomeVerifier
from app.models.actions import Action, ActionKind, ActionStatus
from app.models.incidents import (
    Fix,
    Incident,
    IncidentStatus,
    SuccessCriteria,
    TimelineEntry,
)

logger = logging.getLogger("floorvox.incidents")

ESCALATE_AFTER_REOPENS = 2

class MachineUnclear(Exception):
    """The supervisor did not name a machine and FloorVox cannot tell which one they mean."""


class IncidentDesk:
    def __init__(
        self,
        repository: IncidentRepository,
        verifier: OutcomeVerifier | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        mirror: NonConformanceMirror | None = None,
    ) -> None:
        self._repo = repository
        self._verifier = verifier or OutcomeVerifier()
        self._now = clock
        self._mirror = mirror

    async def settle(self) -> None:
        """Waits until the ERP copies of all incident changes are written. Used by requests
        that end right after a decision (console clicks): on Cloud Run the CPU may be
        throttled once the response is sent, so background work would stall."""
        if self._mirror:
            await self._mirror.drain()

    # Reads used by the agent's tools and the console

    async def open_for_machine(self, machine: str) -> Incident | None:
        return await self._repo.open_for_machine(machine)

    async def recent(self, limit: int = 50) -> list[Incident]:
        return await self._repo.recent(limit)

    async def resolve_machine(self, machine: str) -> str:
        """The machine the supervisor means. Named: that one. Not named: the one machine with an
        open incident, or, if none is open, the machine of the latest incident (a release right
        after closing). Raises MachineUnclear only when it is genuinely ambiguous."""
        if machine.strip():
            return machine.strip().upper()
        incidents = await self._repo.recent(200)
        open_machines = sorted({i.machine for i in incidents if i.status.open})
        if len(open_machines) == 1:
            return open_machines[0]
        if open_machines:
            raise MachineUnclear(
                f"Open incidents on {', '.join(open_machines)}. Ask which machine."
            )
        if incidents:
            return incidents[0].machine
        raise MachineUnclear("There is no incident yet. Ask which machine.")

    async def get(self, incident_id: str) -> Incident | None:
        return await self._repo.get(incident_id)

    async def mark_investigating(self, incident: Incident, note: str) -> Incident:
        if incident.status in (
            IncidentStatus.REPORTED,
            IncidentStatus.ON_HOLD,
            IncidentStatus.REOPENED,
        ):
            return await self._advance(incident, IncidentStatus.INVESTIGATING, note, "FloorVox")
        return incident

    async def safety_already_read(self, incident_id: str, passage_ids: list[str]) -> set[str]:
        """Which of these safety passages were already read aloud in this incident. The rest
        are recorded as read now: they are read word for word once per incident (a new
        incident is a new job, so its steps are read again)."""
        incident = await self._repo.get(incident_id)
        if incident is None:
            return set()
        already = {p for p in passage_ids if p in incident.safety_read}
        new = [p for p in passage_ids if p not in incident.safety_read]
        if new:
            incident.safety_read.extend(new)
            await self._repo.save(incident)
        return already

    # Reacting to the supervisor's decisions

    async def on_action(self, action: Action) -> Incident | None:
        """Called by ActionDesk whenever an action is committed or undone."""
        if action.status == ActionStatus.COMMITTED:
            return await self._on_committed(action)
        if action.status == ActionStatus.UNDONE:
            return await self._on_undone(action)
        return None

    async def _on_committed(self, action: Action) -> Incident | None:
        by = action.decided_by
        if action.kind == ActionKind.REJECTION:
            incident = await self._repo.open_for_machine(action.machine or "")
            if incident is None:
                incident = Incident(
                    id=f"INC-{uuid.uuid4().hex[:6].upper()}",
                    machine=action.machine or "",
                    batch=action.batch,
                    defect=action.reason,
                    opened_at=self._now(),
                )
            note = f"{action.quantity:g} pieces rejected, {action.reason}"
            return await self._advance(incident, IncidentStatus.REPORTED, note, by, action)

        incident = await self._incident_for(action)
        if incident is None:
            return None
        if action.kind == ActionKind.HOLD:
            note = f"Batch {action.batch} quarantined, {action.machine} stopped"
            return await self._advance(incident, IncidentStatus.ON_HOLD, note, by, action)
        if action.kind == ActionKind.FIX:
            criteria = SuccessCriteria.model_validate(action.details["criteria"])
            incident.fixes.append(
                Fix(
                    id=action.details["fix_id"],
                    description=action.reason,
                    criteria=criteria,
                    approved_at=self._now(),
                    approved_by=by,
                )
            )
            note = f"{action.details['fix_id']}: {action.reason} ({criteria.describe()})"
            return await self._advance(incident, IncidentStatus.ACTION_APPROVED, note, by, action)
        if action.kind == ActionKind.VERIFICATION:
            return await self._verify(incident, action)
        if action.kind in (ActionKind.RELEASE, ActionKind.PURCHASE):
            return await self._note(incident, action.title, by, action)
        return None

    async def _verify(self, incident: Incident, action: Action) -> Incident:
        fix = incident.current_fix
        trial, defective = action.details["trial_pieces"], action.details["defective"]
        result = self._verifier.check(fix.criteria, trial, defective)
        fix.result = result
        by = action.decided_by
        await self._advance(
            incident,
            IncidentStatus.VERIFYING,
            f"Trial after {fix.id}: {defective} of {trial} defective",
            by,
            action,
        )
        if result.passed:
            incident.closed_at = self._now()
            note = f"Criteria met ({fix.criteria.describe()})"
            return await self._advance(incident, IncidentStatus.CLOSED, note, "FloorVox verifier")
        incident.reopen_count += 1
        note = f"Not improved: {fix.description} did not meet {fix.criteria.describe()}"
        if incident.reopen_count >= ESCALATE_AFTER_REOPENS and not incident.escalated:
            incident.escalated = True
            note += f". Escalated to the plant lead after {incident.reopen_count} reopens"
        return await self._advance(incident, IncidentStatus.REOPENED, note, "FloorVox verifier")

    async def _on_undone(self, action: Action) -> Incident | None:
        incident = await self._incident_for(action)
        if incident is None:
            return None
        only_the_report = incident.action_ids == [action.id] and not incident.fixes
        if action.kind == ActionKind.REJECTION and only_the_report:
            incident.closed_at = self._now()
            note = f"Cancelled: {action.title} was undone"
            return await self._advance(incident, IncidentStatus.CANCELLED, note, action.decided_by)
        if action.kind == ActionKind.FIX and incident.fixes:
            incident.fixes.pop()
            incident.status = IncidentStatus.INVESTIGATING
        elif action.kind == ActionKind.VERIFICATION and incident.current_fix:
            if incident.status == IncidentStatus.REOPENED:
                incident.reopen_count -= 1
            incident.current_fix.result = None
            incident.status, incident.closed_at = IncidentStatus.ACTION_APPROVED, None
        return await self._note(incident, f"Undone: {action.title}", action.decided_by)

    # Helpers

    async def _incident_for(self, action: Action) -> Incident | None:
        if action.incident_id:
            return await self._repo.get(action.incident_id)
        return await self._repo.open_for_machine(action.machine or "")

    async def _advance(
        self,
        incident: Incident,
        status: IncidentStatus,
        note: str,
        by: str | None,
        action: Action | None = None,
    ) -> Incident:
        incident.status = status
        incident.timeline.append(TimelineEntry(at=self._now(), status=status, note=note, by=by))
        if action and action.id not in incident.action_ids:
            incident.action_ids.append(action.id)
        await self._repo.save(incident)
        if self._mirror:
            self._mirror.schedule(incident.id)
        logger.info(
            "incident",
            extra={"fields": {"incident_id": incident.id, "status": status.value, "note": note}},
        )
        return incident

    async def _note(
        self, incident: Incident, note: str, by: str | None, action: Action | None = None
    ) -> Incident:
        return await self._advance(incident, incident.status, note, by, action)
