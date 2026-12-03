from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from app.incidents.repository import IncidentRepository
from app.incidents.verifier import OutcomeVerifier
from app.models.actions import Action, ActionKind, ActionStatus
from app.models.incidents import (
    Incident,
    IncidentStatus,
    SuccessCriteria,
    TimelineEntry,
    WorkOrder,
)

logger = logging.getLogger("floorvox.incidents")

ESCALATE_AFTER_REOPENS = 2


class IncidentDesk:
    def __init__(
        self,
        repository: IncidentRepository,
        verifier: OutcomeVerifier | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repository
        self._verifier = verifier or OutcomeVerifier()
        self._now = clock

    # Reads used by the agent's tools and the console

    async def open_for_machine(self, machine: str) -> Incident | None:
        return await self._repo.open_for_machine(machine)

    async def recent(self, limit: int = 50) -> list[Incident]:
        return await self._repo.recent(limit)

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
        if action.kind == ActionKind.WORK_ORDER:
            criteria = SuccessCriteria.model_validate(action.details["criteria"])
            incident.work_orders.append(
                WorkOrder(
                    id=action.details["work_order_id"],
                    fix=action.reason,
                    criteria=criteria,
                    approved_at=self._now(),
                    approved_by=by,
                )
            )
            note = f"{action.details['work_order_id']}: {action.reason} ({criteria.describe()})"
            return await self._advance(incident, IncidentStatus.ACTION_APPROVED, note, by, action)
        if action.kind == ActionKind.VERIFICATION:
            return await self._verify(incident, action)
        if action.kind in (ActionKind.RELEASE, ActionKind.PURCHASE):
            return await self._note(incident, action.title, by, action)
        return None

    async def _verify(self, incident: Incident, action: Action) -> Incident:
        work_order = incident.current_work_order
        trial, defective = action.details["trial_pieces"], action.details["defective"]
        result = self._verifier.check(work_order.criteria, trial, defective)
        work_order.result = result
        by = action.decided_by
        await self._advance(
            incident,
            IncidentStatus.VERIFYING,
            f"Trial after {work_order.id}: {defective} of {trial} defective",
            by,
            action,
        )
        if result.passed:
            incident.closed_at = self._now()
            note = f"Criteria met ({work_order.criteria.describe()})"
            return await self._advance(incident, IncidentStatus.CLOSED, note, "FloorVox verifier")
        incident.reopen_count += 1
        note = f"Not improved: {work_order.fix} did not meet {work_order.criteria.describe()}"
        if incident.reopen_count >= ESCALATE_AFTER_REOPENS and not incident.escalated:
            incident.escalated = True
            note += f". Escalated to the plant lead after {incident.reopen_count} reopens"
        return await self._advance(incident, IncidentStatus.REOPENED, note, "FloorVox verifier")

    async def _on_undone(self, action: Action) -> Incident | None:
        incident = await self._incident_for(action)
        if incident is None:
            return None
        if action.kind == ActionKind.WORK_ORDER and incident.work_orders:
            incident.work_orders.pop()
            incident.status = IncidentStatus.INVESTIGATING
        elif action.kind == ActionKind.VERIFICATION and incident.current_work_order:
            if incident.status == IncidentStatus.REOPENED:
                incident.reopen_count -= 1
            incident.current_work_order.result = None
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
        logger.info(
            "incident",
            extra={"fields": {"incident_id": incident.id, "status": status.value, "note": note}},
        )
        return incident

    async def _note(
        self, incident: Incident, note: str, by: str | None, action: Action | None = None
    ) -> Incident:
        return await self._advance(incident, incident.status, note, by, action)
