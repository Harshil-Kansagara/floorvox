from datetime import UTC, datetime, timedelta

import pytest

from app.actions.desk import ActionDesk, ActionError
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.models.actions import ActionStatus
from app.models.erp import DocStatus, MachineStatus
from app.policy.engine import PolicyEngine


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 3, 10, 42, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def make() -> tuple[ActionDesk, InMemoryErpGateway, ActionEvents, Clock]:
    erp, events, clock = InMemoryErpGateway(), ActionEvents(), Clock()
    desk = ActionDesk(erp, InMemoryActionLedger(), PolicyEngine(), events, clock)
    return desk, erp, events, clock


async def test_rejection_flow_moves_stock_only_after_confirm() -> None:
    desk, erp, _, _ = make()
    result = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    assert result.ok and "45 pieces rejected" in result.message
    assert "drafts the hold" in result.message  # 15% > 5%
    assert result.action.details["suggest_hold"] is True
    assert result.action.erp_refs[0].docstatus == DocStatus.DRAFT
    assert await erp.batch_qty("B-217", "finished") == 300

    done = await desk.confirm(result.action.id, "supervisor (voice)", "haan")
    assert done.status == ActionStatus.COMMITTED and done.consent == "haan"
    assert await erp.batch_qty("B-217", "rejected") == 45


async def test_impossible_quantity_is_refused_without_a_draft() -> None:
    desk, _, _, _ = make()
    result = await desk.propose_rejection("s1", "CNC-3", "B-217", 500, "chatter marks")
    assert not result.ok and "only 300" in result.message
    assert await desk.recent() == []


async def test_hold_quarantines_batch_and_stops_machine_and_undo_restores() -> None:
    desk, erp, _, clock = make()
    proposal = await desk.propose_hold("s1", "CNC-3", "B-217", "reject rate 15%")
    held = await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")
    assert await erp.batch_qty("B-217", "quarantine") == 300
    assert await erp.machine_status("CNC-3") == MachineStatus.PROBLEM

    clock.now += timedelta(seconds=60)
    undone = await desk.undo(held.id, "supervisor")
    assert undone.status == ActionStatus.UNDONE
    assert await erp.batch_qty("B-217", "finished") == 300
    assert await erp.machine_status("CNC-3") == MachineStatus.PRODUCTION


async def test_undo_window_closes() -> None:
    desk, _, _, clock = make()
    proposal = await desk.propose_rejection("s1", "CNC-3", "B-217", 10, "burr")
    await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")
    clock.now += timedelta(minutes=3)
    with pytest.raises(ActionError, match="undo window"):
        await desk.undo(proposal.action.id, "supervisor")


async def test_nahi_discards_the_draft() -> None:
    desk, erp, _, _ = make()
    proposal = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    discarded = await desk.discard(proposal.action.id, "supervisor (voice)", "nahi")
    assert discarded.status == ActionStatus.DISCARDED
    with pytest.raises(ActionError):
        await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")


async def test_expensive_purchase_waits_for_plant_lead() -> None:
    desk, _, _, _ = make()
    proposal = await desk.propose_purchase("s1", "SPR-BRG-7014", 1, "bearing worn")
    assert proposal.action.requires_approval and "18,400" in proposal.message
    waiting = await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")
    assert waiting.status == ActionStatus.NEEDS_APPROVAL
    assert waiting.erp_refs[0].docstatus == DocStatus.DRAFT
    approved = await desk.approve(proposal.action.id, "plant lead")
    assert approved.status == ActionStatus.COMMITTED
    assert approved.erp_refs[0].docstatus == DocStatus.SUBMITTED


async def test_every_change_is_published() -> None:
    desk, _, events, _ = make()
    with events.subscribe() as queue:
        proposal = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
        await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")
        statuses = [queue.get_nowait().status, queue.get_nowait().status]
    assert statuses == [ActionStatus.PROPOSED, ActionStatus.COMMITTED]


# Incident actions: fixes, trial results and releases


def make_with_incidents() -> tuple[ActionDesk, InMemoryErpGateway, IncidentDesk]:
    erp, clock = InMemoryErpGateway(), Clock()
    incidents = IncidentDesk(InMemoryIncidentRepository(), clock=clock)
    desk = ActionDesk(
        erp, InMemoryActionLedger(), PolicyEngine(), ActionEvents(), clock, incidents=incidents
    )
    return desk, erp, incidents


async def commit(desk: ActionDesk, result) -> None:
    assert result.ok, result.message
    await desk.confirm(result.action.id, "supervisor (voice)", "haan")


async def test_committed_rejection_is_linked_to_its_incident() -> None:
    desk, _, incidents = make_with_incidents()
    proposal = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    assert proposal.action.incident_id is None  # no incident until the supervisor says yes
    committed = await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")
    incident = await incidents.open_for_machine("CNC-3")
    assert committed.incident_id == incident.id
    assert incident.action_ids == [committed.id]


async def test_fix_needs_an_open_incident_and_sensible_criteria() -> None:
    desk, _, _ = make_with_incidents()
    none_open = await desk.propose_fix("s1", "CNC-3", "reduce load", 10, 0, "")
    assert not none_open.ok and "no open incident" in none_open.message
    await commit(desk, await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks"))
    for trial, allowed in ((0, 0), (10, 10), (10, -1)):
        assert not (await desk.propose_fix("s1", "CNC-3", "x", trial, allowed, "")).ok


async def test_fix_read_back_states_the_criteria_and_nothing_changes_before_yes() -> None:
    desk, _, incidents = make_with_incidents()
    await commit(desk, await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks"))
    proposal = await desk.propose_fix("s1", "CNC-3", "reduce cutting load", 10, 0, "")
    assert proposal.action.read_back == (
        "Fix on CNC-3: reduce cutting load. Success: 10 trial pieces, at most 0 with chatter marks."
    )
    assert proposal.action.erp_refs == []  # a fix is FloorVox's record, not an ERP document
    assert (await incidents.open_for_machine("CNC-3")).fixes == []


async def test_trial_is_refused_once_the_fix_already_has_a_result() -> None:
    desk, _, _ = make_with_incidents()
    await commit(desk, await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks"))
    await commit(desk, await desk.propose_fix("s1", "CNC-3", "reduce load", 10, 0, ""))
    await commit(desk, await desk.propose_verification("s1", "CNC-3", 10, 3))
    again = await desk.propose_verification("s1", "CNC-3", 10, 0)
    assert not again.ok and "No fix on CNC-3 is waiting" in again.message


async def test_release_moves_stock_back_and_restarts_machine_and_undo_reverses_it() -> None:
    desk, erp, _ = make_with_incidents()
    await commit(desk, await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks"))
    await commit(desk, await desk.propose_hold("s1", "CNC-3", "B-217", "reject rate 15%"))
    refused = await desk.propose_release("s1", "CNC-3", "B-217")
    assert not refused.ok and refused.action is None

    await commit(desk, await desk.propose_fix("s1", "CNC-3", "replace bearing", 10, 0, ""))
    await commit(desk, await desk.propose_verification("s1", "CNC-3", 10, 0))
    release = await desk.propose_release("s1", "CNC-3", "B-217")
    assert release.ok and release.action.quantity == 255
    assert release.action.read_back == (
        "Release batch B-217 (255 pieces back to Finished Goods) and restart CNC-3."
    )
    assert release.action.erp_refs[0].docstatus == DocStatus.DRAFT
    assert await erp.batch_qty("B-217", "quarantine") == 255  # draft only

    done = await desk.confirm(release.action.id, "supervisor (voice)", "haan")
    assert done.status == ActionStatus.COMMITTED
    assert await erp.batch_qty("B-217", "finished") == 255
    assert await erp.machine_status("CNC-3") == MachineStatus.PRODUCTION

    undone = await desk.undo(release.action.id, "supervisor (voice)")
    assert undone.status == ActionStatus.UNDONE
    assert await erp.batch_qty("B-217", "quarantine") == 255
    assert await erp.machine_status("CNC-3") == MachineStatus.PROBLEM


async def test_desk_without_incidents_refuses_incident_actions() -> None:
    desk, _, _, _ = make()
    assert not (await desk.propose_fix("s1", "CNC-3", "x", 10, 0, "")).ok
    assert not (await desk.propose_verification("s1", "CNC-3", 10, 0)).ok
    assert not (await desk.propose_release("s1", "CNC-3", "B-217")).ok


async def test_release_is_refused_when_nothing_was_held() -> None:
    desk, erp, _ = make_with_incidents()
    await commit(desk, await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks"))
    await commit(desk, await desk.propose_fix("s1", "CNC-3", "replace bearing", 10, 0, ""))
    await commit(desk, await desk.propose_verification("s1", "CNC-3", 10, 0))
    release = await desk.propose_release("s1", "CNC-3", "B-217")
    assert not release.ok and "Nothing to release" in release.message
    assert await erp.batch_qty("B-217", "finished") == 255


async def test_release_only_restarts_the_machine_when_no_pieces_are_held() -> None:
    desk, erp, _ = make_with_incidents()
    await commit(desk, await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks"))
    await erp.set_machine_status("CNC-3", MachineStatus.PROBLEM)  # stopped by hand in the ERP
    await commit(desk, await desk.propose_fix("s1", "CNC-3", "replace bearing", 10, 0, ""))
    await commit(desk, await desk.propose_verification("s1", "CNC-3", 10, 0))
    release = await desk.propose_release("s1", "CNC-3", "B-217")
    assert release.ok and release.action.read_back == "Restart CNC-3."
    assert release.action.erp_refs == []


async def test_a_repeated_proposal_returns_the_open_one_instead_of_a_second_draft() -> None:
    desk, _, _ = make_with_incidents()
    first = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    again = await desk.propose_rejection("s1", "cnc-3", "B-217", 45.0, "chatter marks")
    assert again.ok and again.action.id == first.action.id
    other_session = await desk.propose_rejection("s2", "CNC-3", "B-217", 45, "chatter marks")
    assert other_session.action.id != first.action.id
    await commit(desk, first)
    fix = await desk.propose_fix("s1", "CNC-3", "replace spindle bearing", 10, 0, "")
    same_fix = await desk.propose_fix("s1", "CNC-3", "Replace spindle bearing", 10, 0, "")
    assert same_fix.action.id == fix.action.id
    different = await desk.propose_fix("s1", "CNC-3", "change insert", 10, 0, "")
    assert different.action.id != fix.action.id


async def test_voice_undo_returns_at_once_and_finishes_in_the_background() -> None:
    desk, erp, incidents = make_with_incidents()
    hold_first = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    await commit(desk, hold_first)
    hold = await desk.propose_hold("s1", "CNC-3", "B-217", "reject rate 15%")
    await commit(desk, hold)

    started = await desk.start_undo(hold.action.id, "supervisor (voice)")
    assert started.status == ActionStatus.UNDOING and started.details["undo"] == "running"
    await desk.drain()

    done = await desk.get(hold.action.id)
    assert done.status == ActionStatus.UNDONE and done.details["undo"] == "done"
    assert await erp.batch_qty("B-217", "quarantine") == 0
    assert await erp.machine_status("CNC-3") == MachineStatus.PRODUCTION


async def test_a_failed_background_undo_leaves_the_action_committed() -> None:
    desk, erp, incidents = make_with_incidents()
    rejection = await desk.propose_rejection("s1", "CNC-3", "B-217", 45, "chatter marks")
    await commit(desk, rejection)

    async def refuse(ref):
        from app.erp.gateway import ErpError

        raise ErpError("Cannot cancel: linked documents exist")

    erp.cancel = refuse
    await desk.start_undo(rejection.action.id, "supervisor (voice)")
    await desk.drain()
    after = await desk.get(rejection.action.id)
    assert after.status == ActionStatus.COMMITTED and after.details["undo"] == "failed"
    assert "linked documents" in after.error
    incident = await incidents.open_for_machine("CNC-3")
    assert incident.status.value == "reported"  # the incident never saw the failed undo


async def test_a_batch_with_one_misheard_letter_resolves_to_the_only_batch_with_its_digits() -> (
    None
):
    from app.actions.references import ReferenceResolver
    from app.erp.memory import InMemoryErpGateway

    resolver = ReferenceResolver(InMemoryErpGateway())
    for spoken in ("E217", "P 217", "D-217"):
        assert (await resolver.batch(spoken)).value == "B-217"
    assert (await resolver.batch("B270")).value is None  # other digits: ask again
    assert (await resolver.batch("EE217")).value is None  # more than one letter: ask again
