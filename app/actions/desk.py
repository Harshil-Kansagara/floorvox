from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from app.actions.events import ActionEvents
from app.actions.ledger import ActionLedger
from app.erp.gateway import ErpError, ErpGateway
from app.models.actions import Action, ActionKind, ActionStatus, ProposalResult
from app.models.erp import DocStatus, MachineStatus
from app.policy.engine import PolicyEngine

logger = logging.getLogger("floorvox.actions")

class ActionError(Exception):
    """A decision that cannot be applied (unknown action, wrong state, undo window over)."""

class ActionDesk:
    def __init__(
        self,
        erp: ErpGateway,
        ledger: ActionLedger,
        policy: PolicyEngine,
        events: ActionEvents,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._erp = erp
        self._ledger = ledger
        self._policy = policy
        self._events = events
        self._now = clock
    
    # Proposals
    
    async def propose_rejection(
        self, session_id: str | None, machine: str, batch: str, quantity: float, defect: str
    ) -> ProposalResult:
        try:
            item_code = await self._erp.batch_item(batch)
            quantities = await self._erp.batch_quantities(batch)
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        check = self._policy.check_rejection(
            quantity, batch, quantities["finished"], sum(quantities.values())
        )
        if not check.allowed:
            return ProposalResult(ok=False, message=check.message)
        reason = defect or "not stated"
        try:
            draft = await self._erp.draft_batch_transfer(
                item_code,
                batch,
                quantity,
                "finished",
                "rejected",
                f"FloorVox: {reason} on {machine}",
            )
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        action = self._new(
            ActionKind.REJECTION,
            session_id,
            title=f"Rejection: {quantity:g} pcs, batch {batch}",
            read_back=f"{machine}, batch {batch}, {quantity:g} pieces rejected, {defect}.",
            machine=machine,
            batch=batch,
            item_code=item_code,
            quantity=quantity,
            reason=reason,
            policy_notes=check.notes,
            erp_refs=[draft],
        )
        await self._store(action)
        message = action.read_back
        if check.suggest_hold:
            message += " After this is confirmed, propose holding the batch and the machine."
        return ProposalResult(ok=True, message=message, action=action)
    
    async def propose_hold(
        self, session_id: str | None, machine: str, batch: str, reason: str
    ) -> ProposalResult:
        try:
            await self._erp.machine_status(machine)
            machine_known = True
        except ErpError:
            machine_known = False
        try:
            item_code = await self._erp.batch_item(batch)
            pieces = await self._erp.batch_qty(batch, "finished")
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        check = self._policy.check_hold(machine_known, pieces)
        if not check.allowed:
            return ProposalResult(ok=False, message=check.message)
        refs = []
        if pieces:
            try:
                refs.append(
                    await self._erp.draft_batch_transfer(
                        item_code,
                        batch,
                        pieces,
                        "finished",
                        "quarantine",
                        f"FloorVox hold: {reason}",
                    )
                )
            except ErpError as exc:
                return ProposalResult(ok=False, message=str(exc))
        action = self._new(
            ActionKind.HOLD,
            session_id,
            title=f"Hold: batch {batch} and {machine}",
            read_back=f"Hold batch {batch} ({pieces:g} pieces to quarantine) and stop {machine}.",
            machine=machine,
            batch=batch,
            item_code=item_code,
            quantity=pieces,
            reason=reason,
            policy_notes=check.notes,
            erp_refs=refs,
        )
        await self._store(action)
        return ProposalResult(ok=True, message=action.read_back, action=action)
    
    async def propose_purchase(
        self, session_id: str | None, item_code: str, quantity: float, reason: str
    ) -> ProposalResult:
        try:
            item, levels = await asyncio.gather(
                self._erp.item_info(item_code), self._erp.stock_levels(item_code)
            )
            in_stock = sum(level.actual_qty for level in levels)
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        value = item.valuation_rate * quantity
        check = self._policy.check_purchase(quantity, value, in_stock)
        if not check.allowed:
            return ProposalResult(ok=False, message=check.message)
        try:
            draft = await self._erp.draft_purchase_request(
                item_code, quantity, date.today() + timedelta(days=2), f"FloorVox: {reason}"
            )
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        approval = " Needs plant lead approval." if check.requires_approval else ""
        action = self._new(
            ActionKind.PURCHASE,
            session_id,
            title=f"Purchase request: {quantity:g} x {item.name}",
            read_back=f"Purchase {quantity:g} {item.name}, about ₹{value:,.0f}.{approval}",
            item_code=item_code,
            quantity=quantity,
            reason=reason,
            value_inr=value,
            policy_notes=check.notes,
            requires_approval=check.requires_approval,
            erp_refs=[draft],
        )
        await self._store(action)
        return ProposalResult(ok=True, message=action.read_back, action=action)
    
    # Decisions
    
    async def confirm(self, action_id: str, decided_by: str, consent: str) -> Action:
        action = await self._require(action_id, ActionStatus.PROPOSED)
        action.decided_at, action.decided_by, action.consent = self._now(), decided_by, consent
        if action.requires_approval:
            action.status = ActionStatus.NEEDS_APPROVAL
            await self._store(action)
            return action
        return await self._commit(action)
    
    async def approve(self, action_id: str, approver: str) -> Action:
        action = await self._require(action_id, ActionStatus.NEEDS_APPROVAL)
        action.decided_by = f"{action.decided_by}; approved by {approver}"
        return await self._commit(action)
    
    async def reject_approval(self, action_id: str, approver: str) -> Action:
        action = await self._require(action_id, ActionStatus.NEEDS_APPROVAL)
        await self._discard_drafts(action)
        action.status = ActionStatus.REJECTED
        action.decided_by = f"{action.decided_by}; rejected by {approver}"
        await self._store(action)
        return action

    async def discard(self, action_id: str, decided_by: str, consent: str = "") -> Action:
        action = await self._require(action_id, ActionStatus.PROPOSED)
        await self._discard_drafts(action)
        action.status = ActionStatus.DISCARDED
        action.decided_at, action.decided_by, action.consent = self._now(), decided_by, consent
        await self._store(action)
        return action

    async def undo(self, action_id: str, decided_by: str) -> Action:
        action = await self._require(action_id, ActionStatus.COMMITTED)
        if action.undo_until and self._now() > action.undo_until:
            raise ActionError("The undo window for this action is over.")
        try:
            for ref in reversed(action.erp_refs):
                if ref.docstatus == DocStatus.SUBMITTED:
                    await self._erp.cancel(ref)
            if action.kind == ActionKind.HOLD and action.previous_machine_status:
                await self._erp.set_machine_status(
                    action.machine, MachineStatus(action.previous_machine_status)
                )
        except ErpError as exc:
            raise ActionError(f"ERP could not undo: {exc}") from exc
        action.erp_refs = [
            r.model_copy(update={"docstatus": DocStatus.CANCELLED}) for r in action.erp_refs
        ]
        action.status = ActionStatus.UNDONE
        action.decided_by = f"{action.decided_by}; undone by {decided_by}"
        await self._store(action)
        return action
    
    # Reads

    async def get(self, action_id: str) -> Action | None:
        return await self._ledger.get(action_id)

    async def recent(self, limit: int = 100) -> list[Action]:
        return await self._ledger.recent(limit)

    async def open_for_session(self, session_id: str) -> list[Action]:
        return [
            a for a in await self._ledger.recent(50) if a.session_id == session_id and a.status.open
        ]
    
    # Internals

    async def _commit(self, action: Action) -> Action:
        try:
            action.erp_refs = [await self._erp.submit(ref) for ref in action.erp_refs]
            if action.kind == ActionKind.HOLD and action.machine:
                previous = await self._erp.set_machine_status(action.machine, MachineStatus.PROBLEM)
                action.previous_machine_status = previous.value
        except ErpError as exc:
            await self._discard_drafts(action)
            action.status, action.error = ActionStatus.FAILED, str(exc)
            await self._store(action)
            return action
        action.status = ActionStatus.COMMITTED
        action.undo_until = self._now() + timedelta(seconds=self._policy.rules.undo_window_s)
        await self._store(action)
        return action

    async def _discard_drafts(self, action: Action) -> None:
        for ref in action.erp_refs:
            if ref.docstatus == DocStatus.DRAFT:
                try:
                    await self._erp.discard(ref)
                except ErpError:
                    logger.warning("Could not delete draft %s %s", ref.doctype, ref.name)

    async def _require(self, action_id: str, status: ActionStatus) -> Action:
        action = await self._ledger.get(action_id)
        if action is None:
            raise ActionError(f"No action {action_id}.")
        if action.status != status:
            raise ActionError(f"Action {action_id} is {action.status.value}, not {status.value}.")
        return action

    def _new(self, kind: ActionKind, session_id: str | None, **fields) -> Action:
        return Action(
            id=f"ACT-{uuid.uuid4().hex[:8].upper()}",
            kind=kind,
            session_id=session_id,
            proposed_at=self._now(),
            **fields,
        )

    async def _store(self, action: Action) -> None:
        await self._ledger.save(action)
        self._events.publish(action)
        logger.info(
            "action",
            extra={
                "fields": {
                    "action_id": action.id,
                    "kind": action.kind.value,
                    "status": action.status.value,
                    "by": action.decided_by,
                    "erp": [f"{r.doctype} {r.name}" for r in action.erp_refs],
                }
            },
        )