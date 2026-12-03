from datetime import UTC, datetime, timedelta

import pytest

from app.actions.desk import ActionDesk, ActionError
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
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
    assert "propose holding" in result.message  # 15% > 5%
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
