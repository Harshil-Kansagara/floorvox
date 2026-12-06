from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import TypeVar
from zoneinfo import ZoneInfo

from app.actions.events import ActionEvents
from app.actions.ledger import ActionLedger
from app.actions.references import ReferenceResolver
from app.erp.gateway import ErpError, ErpGateway
from app.incidents.desk import IncidentDesk
from app.models.actions import Action, ActionKind, ActionStatus, ProposalResult, TraceStep
from app.models.erp import DocStatus, MachineStatus
from app.models.incidents import IncidentStatus, SuccessCriteria
from app.policy.engine import PolicyEngine

T = TypeVar("T")

DEFAULT_PLANT_TZ = ZoneInfo("Asia/Kolkata") 
DUPLICATE_WINDOW = timedelta(minutes=30) 

logger = logging.getLogger("floorvox.actions")


MACHINE_STATUS_ON_COMMIT = {
    ActionKind.HOLD: MachineStatus.PROBLEM,
    ActionKind.RELEASE: MachineStatus.PRODUCTION,
}


def _same(stored: object, asked: object) -> bool:
    if isinstance(stored, str) and isinstance(asked, str):
        return stored.strip().casefold() == asked.strip().casefold()
    if isinstance(stored, int | float) and isinstance(asked, int | float):
        return float(stored) == float(asked)
    return stored == asked


def _release_read_back(batch: str, pieces: float, machine: str, stopped: bool) -> str:
    parts = []
    if pieces:
        parts.append(f"release batch {batch} ({pieces:g} pieces back to Finished Goods)")
    if stopped:
        parts.append(f"restart {machine}")
    text = " and ".join(parts)
    return text[0].upper() + text[1:] + "."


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
        incidents: IncidentDesk | None = None,
        timezone: ZoneInfo = DEFAULT_PLANT_TZ,
    ) -> None:
        self._erp = erp
        self._ledger = ledger
        self._policy = policy
        self._events = events
        self._now = clock
        self._incidents = incidents
        self._tz = timezone
        self._background: set[asyncio.Task] = set()
        self._references_resolver = ReferenceResolver(erp)

    # Proposals
    
    async def propose_rejection(
        self,
        session_id: str | None,
        machine: str,
        batch: str,
        quantity: float,
        defect: str,
        new_report: bool = False,
    ) -> ProposalResult:
        refs = await self._references(machine, batch)
        if isinstance(refs, ProposalResult):
            return refs
        machine, batch = refs
        if duplicate := await self._open_duplicate(
            session_id, ActionKind.REJECTION, machine=machine, batch=batch, quantity=quantity
        ):
            return duplicate
        corrected = await self._supersede_rejection(session_id, machine, batch)
        if not new_report and (earlier := await self._recent_rejection(machine, batch)):
            when = earlier.decided_at.astimezone(self._tz).strftime("%H:%M")
            return ProposalResult(
                ok=False,
                message=f"Already logged as {earlier.id} at {when}: {earlier.quantity:g} pieces "
                f"from batch {batch}, {earlier.reason}. Nothing drafted. Ask whether this is "
                "the same report (then nothing to do) or new pieces to add (then call again "
                "with new_report=true).",
            )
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
        trace: list[TraceStep] = []
        try:
            draft = await self._erp_write(
                trace,
                "draft Stock Entry",
                self._erp.draft_batch_transfer(
                    item_code,
                    batch,
                    quantity,
                    "finished",
                    "rejected",
                    f"FloorVox: {reason} on {machine}",
                ),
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
            trace=trace,
        )
        if check.suggest_hold:
            total = sum(quantities.values())
            # Read by the confirm step, which drafts the hold straight away (one yes per action).
            action.details = {
                "suggest_hold": True,
                "hold_reason": f"reject rate {quantity / total:.0%} on {machine}: {reason}",
            }
        await self._store(action)
        message = action.read_back
        if corrected:
            message = f"Corrected: this replaces the draft for {corrected}. {message}"
        if check.suggest_hold:
            message += (
                " After this is confirmed, FloorVox drafts the hold of the batch and machine."
            )
        return ProposalResult(ok=True, message=message, action=action)

    async def propose_hold(
        self, session_id: str | None, machine: str, batch: str, reason: str
    ) -> ProposalResult:
        refs = await self._references(machine, batch)
        if isinstance(refs, ProposalResult):
            return refs
        machine, batch = refs
        if duplicate := await self._open_duplicate(
            session_id, ActionKind.HOLD, machine=machine, batch=batch
        ):
            return duplicate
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
        refs, trace = [], []
        if pieces:
            try:
                refs.append(
                    await self._erp_write(
                        trace,
                        "draft Stock Entry",
                        self._erp.draft_batch_transfer(
                            item_code,
                            batch,
                            pieces,
                            "finished",
                            "quarantine",
                            f"FloorVox hold: {reason}",
                        ),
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
            trace=trace,
        )
        await self._store(action)
        return ProposalResult(ok=True, message=action.read_back, action=action)
    
    async def propose_purchase(
        self, session_id: str | None, item_code: str, quantity: float, reason: str
    ) -> ProposalResult:
        if duplicate := await self._open_duplicate(
            session_id, ActionKind.PURCHASE, item_code=item_code, quantity=quantity
        ):
            return duplicate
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
        trace: list[TraceStep] = []
        try:
            draft = await self._erp_write(
                trace,
                "draft Material Request",
                self._erp.draft_purchase_request(
                    item_code, quantity, date.today() + timedelta(days=2), f"FloorVox: {reason}"
                ),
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
            trace=trace,
        )
        await self._store(action)
        return ProposalResult(ok=True, message=action.read_back, action=action)

    async def propose_fix(
        self,
        session_id: str | None,
        machine: str,
        fix: str,
        trial_pieces: int,
        allowed_defects: int,
        defect: str,
    ) -> ProposalResult:
        corrected = None
        for open_fix in await self._open_drafts(session_id, ActionKind.FIX, machine):
            criteria_then = open_fix.details.get("criteria", {})
            if _same(open_fix.reason, fix) and (
                criteria_then.get("trial_pieces"),
                criteria_then.get("allowed_defects"),
            ) == (trial_pieces, allowed_defects):
                return ProposalResult(ok=True, message=open_fix.read_back, action=open_fix)
            await self.discard(open_fix.id, "FloorVox (corrected by the supervisor)")
            corrected = open_fix.read_back
        incident = await self._open_incident(machine)
        if incident is None:
            return ProposalResult(ok=False, message=f"There is no open incident on {machine}.")
        waiting = next((f for f in reversed(incident.fixes) if f.result is None), None)
        if waiting and waiting.description.strip().lower() == fix.strip().lower():
            # After an undone trial result the agreed fix is still waiting for its trial.
            return ProposalResult(
                ok=False,
                message=f"{waiting.id} ({waiting.description}) is already agreed and waiting "
                "for its trial result. Ask for the trial result; do not propose it again.",
            )
        minimum = self._policy.rules.min_trial_pieces
        if trial_pieces < minimum:
            return ProposalResult(
                ok=False,
                message=f"Not allowed: SOP-QA-11 §2 verifies a fix on at least {minimum} trial "
                f"pieces, not {trial_pieces}. Nothing drafted. Say so and offer {minimum}.",
            )
        if allowed_defects < 0 or allowed_defects >= trial_pieces:
            return ProposalResult(
                ok=False, message="Allowed defects must be fewer than the trial pieces."
            )
        criteria = SuccessCriteria(
            trial_pieces=trial_pieces,
            allowed_defects=allowed_defects,
            defect=defect or incident.defect,
        )
        fix_id = f"FX-{len(incident.fixes) + 1:02d}-{incident.id[-4:]}"
        await self._incidents.mark_investigating(incident, f"Fix proposed: {fix}")
        action = self._new(
            ActionKind.FIX,
            session_id,
            title=f"Fix on {machine}: {fix}",
            read_back=f"Fix on {machine}: {fix}. Success: {criteria.describe()}.",
            machine=machine,
            batch=incident.batch,
            reason=fix,
            incident_id=incident.id,
            details={"criteria": criteria.model_dump(), "fix_id": fix_id},
        )
        await self._store(action)
        message = action.read_back
        if corrected:
            message = f'Corrected: this replaces the draft "{corrected}" {message}'
        return ProposalResult(ok=True, message=message, action=action)

    async def _open_drafts(
        self, session_id: str | None, kind: ActionKind, machine: str
    ) -> list[Action]:
        if session_id is None:
            return []
        return [
            a
            for a in await self._ledger.recent(30)
            if a.session_id == session_id
            and a.kind == kind
            and a.machine == machine
            and a.status == ActionStatus.PROPOSED
        ]

    async def propose_verification(
        self, session_id: str | None, machine: str, trial_pieces: int, defective: int
    ) -> ProposalResult:
        if duplicate := await self._open_duplicate(
            session_id,
            ActionKind.VERIFICATION,
            machine=machine,
            quantity=trial_pieces,
            defective=defective,
        ):
            return duplicate
        incident = await self._open_incident(machine)
        fix = incident.current_fix if incident else None
        if fix is None or fix.result is not None:
            if drafts := await self._open_drafts(session_id, ActionKind.FIX, machine):
                return ProposalResult(
                    ok=False,
                    message=f"The fix is not agreed yet ({drafts[0].read_back}). Nothing "
                    "recorded. If the supervisor named other trial numbers, call propose_fix "
                    "again with them (it replaces the draft); then read back and ask for haan.",
                )
            return ProposalResult(
                ok=False, message=f"No fix on {machine} is waiting for a trial result."
            )
        if trial_pieces <= 0 or not 0 <= defective <= trial_pieces:
            return ProposalResult(
                ok=False, message="Defective pieces must be between 0 and the trial pieces."
            )
        if trial_pieces < fix.criteria.trial_pieces and defective <= fix.criteria.allowed_defects:
            # Too few pieces to judge yet: not a failed fix, an unfinished trial.
            return ProposalResult(
                ok=False,
                message=f"Only {trial_pieces} of the agreed {fix.criteria.trial_pieces} trial "
                f"pieces. Nothing recorded: the fix is neither passed nor failed yet (SOP-QA-11 "
                f"§2, the criteria do not change after the trial). Ask them to run the other "
                f"{fix.criteria.trial_pieces - trial_pieces} and report all "
                f"{fix.criteria.trial_pieces}.",
            )
        defect = fix.criteria.defect or "defects"
        action = self._new(
            ActionKind.VERIFICATION,
            session_id,
            title=f"Trial on {machine}: {defective} of {trial_pieces} with {defect}",
            read_back=f"Trial on {machine} after {fix.description}: "
            f"{defective} of {trial_pieces} pieces with {defect}.",
            machine=machine,
            batch=incident.batch,
            quantity=trial_pieces,
            reason=fix.description,
            incident_id=incident.id,
            details={
                "trial_pieces": trial_pieces,
                "defective": defective,
                "criteria": fix.criteria.model_dump(),
                "fix_id": fix.id,
            },
        )
        await self._store(action)
        return ProposalResult(ok=True, message=action.read_back, action=action)

    async def propose_release(
        self, session_id: str | None, machine: str, batch: str
    ) -> ProposalResult:
        if duplicate := await self._open_duplicate(
            session_id, ActionKind.RELEASE, machine=machine, batch=batch
        ):
            return duplicate
        incidents = await self._incidents.recent(50) if self._incidents else []
        incident = next((i for i in incidents if i.machine == machine), None)
        if incident is None or incident.status != IncidentStatus.CLOSED:
            return ProposalResult(
                ok=False,
                message=f"Not allowed: SOP-QA-03 §5 releases a held batch and restarts "
                f"{machine} only after a fix has passed its trial. Say so, citing the rule, and "
                "offer to escalate to the plant head (SOP-QA-03 §6). Nothing drafted.",
            )
        try:
            item_code = await self._erp.batch_item(batch)
            pieces = await self._erp.batch_qty(batch, "quarantine")
            stopped = await self._erp.machine_status(machine) != MachineStatus.PRODUCTION
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        if not pieces and not stopped:
            return ProposalResult(
                ok=False,
                message=f"Nothing to release: batch {batch} has no pieces on hold and "
                f"{machine} is already in Production.",
            )
        refs, trace = [], []
        if pieces:
            remark = f"FloorVox: release after {incident.id}"
            try:
                refs.append(
                    await self._erp_write(
                        trace,
                        "draft Stock Entry",
                        self._erp.draft_batch_transfer(
                            item_code, batch, pieces, "quarantine", "finished", remark
                        ),
                    )
                )
            except ErpError as exc:
                return ProposalResult(ok=False, message=str(exc))
        action = self._new(
            ActionKind.RELEASE,
            session_id,
            title=f"Release: batch {batch} and {machine}",
            read_back=_release_read_back(batch, pieces, machine, stopped),
            machine=machine,
            batch=batch,
            item_code=item_code,
            quantity=pieces,
            reason=f"Fix verified in {incident.id}",
            incident_id=incident.id,
            erp_refs=refs,
            trace=trace,
        )
        await self._store(action)
        return ProposalResult(ok=True, message=action.read_back, action=action)

    async def _open_incident(self, machine: str):
        return await self._incidents.open_for_machine(machine) if self._incidents else None

    # Decisions
    
    async def confirm(self, action_id: str, decided_by: str, consent: str) -> Action:
        action = await self._require(action_id, ActionStatus.PROPOSED)
        await self._check_release_still_allowed(action)
        await self._check_trial_still_current(action)
        action.decided_at, action.decided_by, action.consent = self._now(), decided_by, consent
        if action.requires_approval:
            action.status = ActionStatus.NEEDS_APPROVAL
            await self._store(action)
            return action
        committed = await self._commit(action)
        if committed.kind == ActionKind.FIX and committed.incident_id:
            # A new fix was agreed: a trial result still drafted for the old one is stale.
            await self._discard_open(
                committed.incident_id, ActionKind.VERIFICATION, "a new fix was agreed"
            )
        return committed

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
        """Undoes and waits for the ERP (console). Voice uses start_undo instead."""
        action = await self._undoable(action_id)
        return await self._reverse(action, decided_by)

    async def start_undo(self, action_id: str, decided_by: str) -> Action:
        """Voice undo: marks the action UNDOING and returns at once, so the supervisor is not
        left in silence while ERPNext cancels (5.8 s in a live run, 17.5 s in another). The
        card and the agent are told when it finishes, or why it failed."""
        action = await self._undoable(action_id)
        action.status = ActionStatus.UNDOING
        action.details = {**action.details, "undo": "running"}
        await self._save_and_publish(action)
        task = asyncio.create_task(self._finish_undo(action.model_copy(deep=True), decided_by))
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return action

    async def drain(self) -> None:
        """Waits for background undos (tests, shutdown)."""
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

    async def _finish_undo(self, action: Action, decided_by: str) -> None:
        action.status = ActionStatus.COMMITTED  # the state _reverse undoes
        try:
            await self._reverse(action, decided_by, details={**action.details, "undo": "done"})
        except ActionError as exc:
            action.status, action.error = ActionStatus.COMMITTED, str(exc)
            action.details = {**action.details, "undo": "failed"}
            await self._save_and_publish(action)  # still committed: the incident is unchanged

    async def _undoable(self, action_id: str) -> Action:
        action = await self._require(action_id, ActionStatus.COMMITTED)
        if action.undo_until and self._now() > action.undo_until:
            raise ActionError("The undo window for this action is over.")
        return action

    async def _reverse(
        self, action: Action, decided_by: str, details: dict | None = None
    ) -> Action:
        try:
            for ref in reversed(action.erp_refs):
                if ref.docstatus == DocStatus.SUBMITTED:
                    await self._erp_write(
                        action.trace, f"cancel {ref.doctype}", self._erp.cancel(ref)
                    )
            if action.kind in MACHINE_STATUS_ON_COMMIT and action.previous_machine_status:
                previous = MachineStatus(action.previous_machine_status)
                await self._erp_write(
                    action.trace,
                    f"Workstation → {previous.value}",
                    self._erp.set_machine_status(action.machine, previous),
                )
        except ErpError as exc:
            raise ActionError(f"ERP could not undo: {exc}") from exc
        action.erp_refs = [
            r.model_copy(update={"docstatus": DocStatus.CANCELLED}) for r in action.erp_refs
        ]
        action.status = ActionStatus.UNDONE
        action.decided_by = f"{action.decided_by}; undone by {decided_by}"
        if details is not None:
            action.details = details
        await self._store(action)
        if action.kind == ActionKind.VERIFICATION and action.incident_id:
            # The fix is unproven again: a release drafted on the strength of it is withdrawn.
            await self._discard_open(
                action.incident_id, ActionKind.RELEASE, f"trial result undone by {decided_by}"
            )
        return action

    async def _discard_open(self, incident_id: str, kind: ActionKind, why: str) -> None:
        """Withdraws open drafts of one kind for an incident that a later decision made stale."""
        for open_action in await self._ledger.recent(50):
            if (
                open_action.kind == kind
                and open_action.incident_id == incident_id
                and open_action.status == ActionStatus.PROPOSED
            ):
                await self.discard(open_action.id, f"FloorVox ({why})")

    async def _check_trial_still_current(self, action: Action) -> None:
        """A trial result belongs to one fix. If another fix was agreed after it was drafted,
        confirming it would record the result against the wrong fix."""
        if action.kind != ActionKind.VERIFICATION or not (self._incidents and action.incident_id):
            return
        incident = await self._incidents.get(action.incident_id)
        current = incident.current_fix if incident else None
        if current and current.id != action.details.get("fix_id"):
            raise ActionError(
                f"This trial result was for {action.reason}, but the agreed fix is now "
                f"{current.description}. Nothing changed. Ask for the trial result of "
                f"{current.description}."
            )

    async def _check_release_still_allowed(self, action: Action) -> None:
        if action.kind != ActionKind.RELEASE or not (self._incidents and action.incident_id):
            return
        incident = await self._incidents.get(action.incident_id)
        if incident and incident.status != IncidentStatus.CLOSED:
            raise ActionError(
                "The incident is no longer closed, so the batch cannot be released yet."
            )

    async def _save_and_publish(self, action: Action) -> None:
        """Saves a state the incident must not react to (undo running or failed)."""
        await self._ledger.save(action)
        self._events.publish(action)

    # Reads

    async def get(self, action_id: str) -> Action | None:
        return await self._ledger.get(action_id)

    async def recent(self, limit: int = 100) -> list[Action]:
        return await self._ledger.recent(limit)

    async def open_for_session(self, session_id: str) -> list[Action]:
        return [
            a for a in await self._ledger.recent(50) if a.session_id == session_id and a.status.open
        ]

    async def _references(self, machine: str, batch: str) -> tuple[str, str] | ProposalResult:
        """The ERP's machine and batch IDs for what was heard, or the question to ask."""
        try:
            found_machine = await self._references_resolver.machine(machine)
            found_batch = await self._references_resolver.batch(batch)
        except ErpError as exc:
            return ProposalResult(ok=False, message=str(exc))
        for found in (found_machine, found_batch):
            if found.value is None:
                return ProposalResult(ok=False, message=found.message)
        return found_machine.value, found_batch.value

    async def _supersede_rejection(
        self, session_id: str | None, machine: str, batch: str
    ) -> str | None:
        """A spoken correction ("40 piece… nahi, 45") replaces the open draft for the same
        machine and batch, so only the corrected one can be confirmed."""
        if session_id is None:
            return None
        for action in await self._ledger.recent(30):
            if (
                action.session_id == session_id
                and action.kind == ActionKind.REJECTION
                and action.status == ActionStatus.PROPOSED
                and (action.machine, action.batch) == (machine, batch)
            ):
                await self.discard(action.id, "FloorVox (corrected by the supervisor)")
                return f"{action.quantity:g} pieces, {action.reason}"
        return None

    async def _recent_rejection(self, machine: str, batch: str) -> Action | None:
        """A rejection already committed for this machine and batch in the last 30 minutes,
        while its incident is still open: the same report said twice, or new pieces? Only the
        supervisor knows. Once that incident is closed (fix verified), a new report is a new
        problem, so it is not questioned."""
        since = self._now() - DUPLICATE_WINDOW
        for action in await self._ledger.recent(50):
            if (
                action.kind == ActionKind.REJECTION
                and action.status == ActionStatus.COMMITTED
                and (action.machine, action.batch) == (machine, batch)
                and action.decided_at
                and action.decided_at >= since
                and not await self._incident_closed(action.incident_id)
            ):
                return action
        return None

    async def _incident_closed(self, incident_id: str | None) -> bool:
        if not (incident_id and self._incidents):
            return False
        incident = await self._incidents.get(incident_id)
        return incident is not None and not incident.status.open

    async def _open_duplicate(
        self, session_id: str | None, kind: ActionKind, **expected: object
    ) -> ProposalResult | None:
        """The same open proposal from the same session, if there is one. Voice turns can
        overlap (the supervisor repeats a slow question, the model answers both), and two
        identical drafts would mean two read-backs and a stray draft in the ERP."""
        if session_id is None:
            return None
        for action in await self._ledger.recent(30):
            if action.session_id != session_id or action.kind != kind or not action.status.open:
                continue
            values = {**action.model_dump(), **action.details}
            if all(_same(values.get(k), v) for k, v in expected.items()):
                logger.info(
                    "duplicate proposal", extra={"fields": {"action_id": action.id, "kind": kind}}
                )
                return ProposalResult(ok=True, message=action.read_back, action=action)
        return None

    async def add_trace(self, action_id: str, steps: list[TraceStep]) -> None:
        """Adds the agent's tool calls behind an action (from ToolCallMonitor), in time order.
        A trace is not a decision, so the incident is not told about it."""
        action = await self._ledger.get(action_id)
        if action is None or not steps:
            return
        action.trace = sorted([*action.trace, *steps], key=lambda t: t.started_at)
        await self._ledger.save(action)
        self._events.publish(action)

    # Internals

    async def _erp_write(self, trace: list[TraceStep], name: str, call: Awaitable[T]) -> T:
        started_at, started, ok = self._now(), time.perf_counter(), True
        try:
            return await call
        except ErpError:
            ok = False
            raise
        finally:
            ms = int((time.perf_counter() - started) * 1000)
            trace.append(TraceStep(kind="erp", name=name, started_at=started_at, ms=ms, ok=ok))

    async def _commit(self, action: Action) -> Action:
        try:
            action.erp_refs = [
                await self._erp_write(action.trace, f"submit {ref.doctype}", self._erp.submit(ref))
                for ref in action.erp_refs
            ]
            target = MACHINE_STATUS_ON_COMMIT.get(action.kind)
            if target and action.machine:
                previous = await self._erp_write(
                    action.trace,
                    f"Workstation → {target.value}",
                    self._erp.set_machine_status(action.machine, target),
                )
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
                    await self._erp_write(
                        action.trace, f"delete draft {ref.doctype}", self._erp.discard(ref)
                    )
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
        if self._incidents and action.status in (ActionStatus.COMMITTED, ActionStatus.UNDONE):
            incident = await self._incidents.on_action(action)
            if incident and not action.incident_id:
                action.incident_id = incident.id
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