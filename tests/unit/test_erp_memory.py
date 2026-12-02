from datetime import date

import pytest

from app.erp.demo_plant import FLANGE, MACHINE, SPINDLE_BEARING
from app.erp.gateway import ErpError
from app.erp.memory import InMemoryErpGateway
from app.models.erp import DocStatus, MachineStatus


async def test_draft_changes_nothing_until_submitted_and_cancel_reverts() -> None:
    erp = InMemoryErpGateway()
    assert await erp.batch_qty("B-217", "finished") == 300

    draft = await erp.draft_batch_transfer(
        FLANGE.code, "B-217", 45, "finished", "rejected", "45 rejected: chatter marks"
    )
    assert draft.docstatus == DocStatus.DRAFT
    assert await erp.batch_qty("B-217", "finished") == 300  # proposal only

    submitted = await erp.submit(draft)
    assert submitted.docstatus == DocStatus.SUBMITTED
    assert await erp.batch_qty("B-217", "finished") == 255
    assert await erp.batch_qty("B-217", "rejected") == 45

    await erp.cancel(submitted)  # undo
    assert await erp.batch_qty("B-217", "finished") == 300
    assert await erp.batch_qty("B-217", "rejected") == 0


async def test_discarded_draft_cannot_be_submitted() -> None:
    erp = InMemoryErpGateway()
    draft = await erp.draft_purchase_request(SPINDLE_BEARING.code, 1, date(2026, 12, 5), "bearing")
    await erp.discard(draft)
    with pytest.raises(ErpError):
        await erp.submit(draft)


async def test_cannot_transfer_more_than_the_batch_holds() -> None:
    erp = InMemoryErpGateway()
    draft = await erp.draft_batch_transfer(FLANGE.code, "B-217", 400, "finished", "quarantine", "")
    with pytest.raises(ErpError, match="Insufficient stock"):
        await erp.submit(draft)


async def test_machine_hold_returns_previous_status_for_undo() -> None:
    erp = InMemoryErpGateway()
    previous = await erp.set_machine_status(MACHINE, MachineStatus.PROBLEM)
    assert previous == MachineStatus.PRODUCTION
    assert await erp.machine_status(MACHINE) == MachineStatus.PROBLEM


async def test_spare_out_of_stock() -> None:
    erp = InMemoryErpGateway()
    assert await erp.stock_levels(SPINDLE_BEARING.code) == []
