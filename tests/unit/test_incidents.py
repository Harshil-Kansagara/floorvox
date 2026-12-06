"""The full reopen story from the deck, through ActionDesk and IncidentDesk."""

from datetime import UTC, datetime, timedelta

import pytest

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.incidents.verifier import OutcomeVerifier
from app.models.erp import MachineStatus
from app.models.incidents import IncidentStatus, SuccessCriteria
from app.policy.engine import PolicyEngine


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 3, 10, 42, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def make():
    clock = Clock()
    erp = InMemoryErpGateway()
    incidents = IncidentDesk(InMemoryIncidentRepository(), clock=clock)
    desk = ActionDesk(
        erp, InMemoryActionLedger(), PolicyEngine(), ActionEvents(), clock, incidents=incidents
    )
    return desk, incidents, erp


async def yes(desk: ActionDesk, result) -> None:
    assert result.ok, result.message
    await desk.confirm(result.action.id, "supervisor (voice)", "haan")


async def test_reject_hold_fix_fails_reopens_second_fix_passes_release() -> None:
    desk, incidents, erp = make()
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    incident = await incidents.open_for_machine("CNC-3")
    assert incident.status == IncidentStatus.REPORTED and incident.defect == "chatter marks"

    await yes(desk, await desk.propose_hold("s", "CNC-3", "B-217", "reject rate 15%"))
    assert (await incidents.get(incident.id)).status == IncidentStatus.ON_HOLD

    # A release is refused while the incident is open.
    refused = await desk.propose_release("s", "CNC-3", "B-217")
    assert not refused.ok and "only after a fix has passed" in refused.message

    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce cutting load", 10, 0, ""))
    approved = await incidents.get(incident.id)
    assert approved.status == IncidentStatus.ACTION_APPROVED
    assert approved.current_fix.criteria.defect == "chatter marks"

    await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 3))
    reopened = await incidents.get(incident.id)
    assert reopened.status == IncidentStatus.REOPENED and reopened.reopen_count == 1
    assert not reopened.escalated

    await yes(desk, await desk.propose_fix("s", "CNC-3", "replace spindle bearing", 10, 0, ""))
    await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 0))
    closed = await incidents.get(incident.id)
    assert closed.status == IncidentStatus.CLOSED and closed.closed_at
    statuses = [entry.status for entry in closed.timeline]
    assert statuses == [
        IncidentStatus.REPORTED,
        IncidentStatus.ON_HOLD,
        IncidentStatus.INVESTIGATING,
        IncidentStatus.ACTION_APPROVED,
        IncidentStatus.VERIFYING,
        IncidentStatus.REOPENED,
        IncidentStatus.INVESTIGATING,
        IncidentStatus.ACTION_APPROVED,
        IncidentStatus.VERIFYING,
        IncidentStatus.CLOSED,
    ]

    await yes(desk, await desk.propose_release("s", "CNC-3", "B-217"))
    assert await erp.batch_qty("B-217", "finished") == 255
    assert await erp.machine_status("CNC-3") == MachineStatus.PRODUCTION
    assert await incidents.open_for_machine("CNC-3") is None


async def test_second_failed_fix_escalates() -> None:
    desk, incidents, _ = make()
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    for fix in ("reduce load", "change insert"):
        await yes(desk, await desk.propose_fix("s", "CNC-3", fix, 10, 0, ""))
        await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 2))
    incident = await incidents.open_for_machine("CNC-3")
    assert incident.reopen_count == 2 and incident.escalated
    assert "Escalated to the plant lead" in incident.timeline[-1].note


async def test_trial_needs_an_agreed_fix_and_valid_numbers() -> None:
    desk, _, _ = make()
    assert not (await desk.propose_verification("s", "CNC-3", 10, 0)).ok  # no incident yet
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    assert not (await desk.propose_verification("s", "CNC-3", 10, 0)).ok  # no fix agreed
    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce load", 10, 0, ""))
    assert not (await desk.propose_verification("s", "CNC-3", 10, 12)).ok


async def test_undoing_a_failed_trial_restores_the_fix() -> None:
    desk, incidents, _ = make()
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce load", 10, 0, ""))
    trial = await desk.propose_verification("s", "CNC-3", 10, 3)
    await yes(desk, trial)
    await desk.undo(trial.action.id, "supervisor")
    incident = await incidents.open_for_machine("CNC-3")
    assert incident.status == IncidentStatus.ACTION_APPROVED and incident.reopen_count == 0
    assert incident.current_fix.result is None


@pytest.mark.parametrize(
    ("pieces", "defective", "passed"), [(10, 0, True), (10, 1, False), (8, 0, False), (12, 0, True)]
)
def test_verifier(pieces: int, defective: int, passed: bool) -> None:
    criteria = SuccessCriteria(trial_pieces=10, allowed_defects=0)
    assert OutcomeVerifier().check(criteria, pieces, defective).passed is passed


def test_step5_records_still_load_after_the_rename() -> None:
    from app.models.actions import Action
    from app.models.incidents import Incident

    action = Action.model_validate(
        {
            "id": "ACT-1",
            "kind": "work_order",
            "title": "Fix on CNC-3: reduce load",
            "read_back": "",
            "proposed_at": "2026-12-03T13:44:00Z",
            "details": {"work_order_id": "WO-01-ABCD"},
        }
    )
    assert action.kind == "fix" and action.details == {"fix_id": "WO-01-ABCD"}
    incident = Incident.model_validate(
        {
            "id": "INC-1",
            "machine": "CNC-3",
            "defect": "chatter marks",
            "opened_at": "2026-12-03T13:40:00Z",
            "work_orders": [
                {
                    "id": "WO-01-ABCD",
                    "fix": "reduce load",
                    "criteria": {"trial_pieces": 10, "allowed_defects": 0},
                    "approved_at": "2026-12-03T13:44:00Z",
                }
            ],
        }
    )
    assert incident.current_fix.description == "reduce load"


async def test_undoing_the_only_rejection_cancels_the_incident() -> None:
    desk, incidents, _ = make()
    proposal = await desk.propose_rejection("s", "CNC-3", "B-217", 15, "chatter marks")
    await yes(desk, proposal)
    incident = await incidents.open_for_machine("CNC-3")
    await desk.undo(proposal.action.id, "supervisor (voice)")
    cancelled = await incidents.get(incident.id)
    assert cancelled.status == IncidentStatus.CANCELLED and not cancelled.status.open
    assert await incidents.open_for_machine("CNC-3") is None


async def test_undoing_a_rejection_after_more_happened_keeps_the_incident() -> None:
    desk, incidents, _ = make()
    first = await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks")
    await yes(desk, first)
    await yes(desk, await desk.propose_hold("s", "CNC-3", "B-217", "reject rate 15%"))
    await desk.undo(first.action.id, "supervisor (voice)")
    assert (await incidents.open_for_machine("CNC-3")).status == IncidentStatus.ON_HOLD
