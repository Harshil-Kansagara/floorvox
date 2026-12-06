"""Tools the floor agent may call. Thin wrappers: every decision is made by ActionDesk and policy.

No `from __future__ import annotations` here: ADK reads these signatures to build the tool schema
the model sees, and needs real types.
"""

import asyncio
from collections.abc import Awaitable, Callable

from google.adk.tools import ToolContext

from app.actions.desk import ActionDesk, ActionError
from app.erp.demo_plant import ITEMS
from app.erp.gateway import ErpError, ErpGateway
from app.incidents.desk import IncidentDesk, MachineUnclear
from app.models.actions import Action, ActionKind, ActionStatus
from app.models.incidents import IncidentStatus
from app.policy.consent import ConsentTracker
from app.policy.heard import defect_was_said


def _session_id(tool_context: ToolContext | None) -> str | None:
    session = getattr(tool_context, "session", None)
    return getattr(session, "id", None)


def _brief(action: Action) -> dict:
    return {
        "action_id": action.id,
        "status": action.status.value,
        "read_back": action.read_back,
        "policy_notes": action.policy_notes,
        "needs_plant_lead_approval": action.requires_approval,
    }


class PlantToolkit:
    """Bound methods registered as ADK function tools on the floor agent."""

    def __init__(
        self,
        desk: ActionDesk,
        erp: ErpGateway,
        consent: ConsentTracker,
        incidents: IncidentDesk | None = None,
        before_work: Callable[[str], Awaitable[dict]] | None = None,
        heard_wait_s: float = 0.0,
    ) -> None:
        # How long to wait for the supervisor's transcript, which can arrive just after the
        # tool call. 0 in tests (no audio); the application sets it for live sessions.
        self._heard_wait_s = heard_wait_s
        self._desk = desk
        self._erp = erp
        self._consent = consent
        self._incidents = incidents
        self._before_work = before_work

    def tools(self) -> list:
        return [
            self.plant_overview,
            self.check_spare_stock,
            self.report_rejection,
            self.propose_hold,
            self.request_spare_part,
            self.incident_status,
            self.propose_fix,
            self.report_trial_result,
            self.propose_release,
            self.confirm_action,
            self.cancel_action,
            self.undo_action,
        ]

    async def plant_overview(self) -> dict:
        """Lists what the ERP has: machines with their status, batches with pieces per
        warehouse, and spare parts with stock. Use it to answer "what is in the ERP", to offer
        the supervisor real choices when a machine or batch is missing or not found, and before
        saying something does not exist.
        """
        try:
            machines, batches = await asyncio.gather(self._erp.machines(), self._erp.batches())
            batch_pieces = await asyncio.gather(
                *(self._erp.batch_quantities(batch) for batch in batches)
            )
            spares = [item for item in ITEMS if not item.batch]
            levels = await asyncio.gather(*(self._erp.stock_levels(i.code) for i in spares))
        except ErpError as exc:
            return {"ok": False, "message": str(exc)}
        return {
            "ok": True,
            "machines": {name: status.value for name, status in machines.items()},
            "batches": {
                batch: {"item": item, "pieces": pieces}
                for (batch, item), pieces in zip(batches.items(), batch_pieces, strict=True)
            },
            "spare_parts": {
                item.name: sum(level.actual_qty for level in item_levels)
                for item, item_levels in zip(spares, levels, strict=True)
            },
        }

    async def check_spare_stock(self, item: str) -> dict:
        """Checks how many of a spare part are in stock in the ERP.

        Args:
            item: Item code or a few words of its name, e.g. "spindle bearing" or "insert".
        """
        code = self._resolve_item(item)
        if code is None:
            return {"found": False, "message": f"No item matching '{item}' in the ERP."}
        try:
            info, levels = await asyncio.gather(
                self._erp.item_info(code), self._erp.stock_levels(code)
            )
        except ErpError as exc:
            return {"found": False, "message": str(exc)}
        return {
            "found": True,
            "item_code": code,
            "item_name": info.name,
            "in_stock": sum(level.actual_qty for level in levels),
            "by_warehouse": {level.warehouse: level.actual_qty for level in levels},
        }

    async def report_rejection(
        self,
        machine: str,
        batch: str,
        quantity: int,
        defect: str,
        tool_context: ToolContext,
        new_report: bool = False,
    ) -> dict:
        """Proposes recording rejected pieces. Creates a draft only; nothing changes yet.

        Call when the supervisor reports rejected pieces and machine, batch and quantity are all
        known. Then read back `read_back` and ask for confirmation.

        Args:
            machine: Machine ID as spoken, e.g. "CNC-3".
            batch: Batch number, e.g. "B-217".
            quantity: Number of rejected pieces; the corrected number if it was corrected.
            defect: The defect exactly as the supervisor said it, e.g. "chatter marks". If
                they did not say it, ask; FloorVox refuses a defect it did not hear.
            new_report: True only after the supervisor said these are new pieces, when
                FloorVox reported the same machine and batch as already logged.
        """
        if not await self._defect_heard(_session_id(tool_context), defect):
            return {
                "ok": False,
                "message": f'Not drafted: the supervisor did not say "{defect}". Ask which '
                "defect it is, wait for the answer, and use their words.",
            }
        result = await self._desk.propose_rejection(
            _session_id(tool_context), machine, batch, quantity, defect, new_report
        )
        return self._proposal(result.ok, result.message, result.action)

    async def _defect_heard(self, session_id: str, defect: str) -> bool:
        """False only when the defect is one FloorVox can check and the supervisor's recent
        words do not contain it. Nothing heard at all (no transcript yet) is not a refusal."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._heard_wait_s
        while True:
            said = self._consent.recent(session_id)
            verdict = defect_was_said(defect, said) if said else None
            if verdict is not False and (said or loop.time() >= deadline):
                return True
            if loop.time() >= deadline:
                return verdict is not False
            await asyncio.sleep(0.2)

    async def propose_hold(
        self, machine: str, batch: str, reason: str, tool_context: ToolContext
    ) -> dict:
        """Proposes holding a batch (moved to quarantine) and stopping its machine. Draft only.

        Args:
            machine: Machine ID, e.g. "CNC-3".
            batch: Batch number, e.g. "B-217".
            reason: Short reason, e.g. "reject rate 15% above 5% limit".
        """
        result = await self._desk.propose_hold(_session_id(tool_context), machine, batch, reason)
        return self._proposal(result.ok, result.message, result.action)

    async def request_spare_part(
        self, item: str, quantity: int, reason: str, tool_context: ToolContext
    ) -> dict:
        """Proposes a purchase request for a spare part. Draft only.

        Args:
            item: Item code or a few words of its name, e.g. "spindle bearing".
            quantity: How many to buy.
            reason: Why it is needed, e.g. "bearing worn on CNC-3".
        """
        code = self._resolve_item(item)
        if code is None:
            return {"ok": False, "message": f"No item matching '{item}' in the ERP."}
        result = await self._desk.propose_purchase(
            _session_id(tool_context), code, quantity, reason
        )
        return self._proposal(result.ok, result.message, result.action)

    async def incident_status(self, machine: str = "") -> dict:
        """The open incident on a machine: its status, the fixes tried and their results, and
        what is waiting. Use it before proposing a fix or recording a trial result.

        Args:
            machine: Machine ID, e.g. "CNC-3". Leave empty if the supervisor did not name one.
        """
        try:
            machine = await self._machine(machine)
        except MachineUnclear as exc:
            return {"open": False, "message": str(exc)}
        incident = await self._incidents.open_for_machine(machine) if self._incidents else None
        if incident is None:
            return {"open": False, "message": f"No open incident on {machine}."}
        return {
            "open": True,
            "incident_id": incident.id,
            "machine": incident.machine,
            "status": incident.status.value,
            "batch": incident.batch,
            "defect": incident.defect,
            "reopen_count": incident.reopen_count,
            "escalated": incident.escalated,
            "fixes": [
                {
                    "fix_id": fix.id,
                    "fix": fix.description,
                    "criteria": fix.criteria.describe(),
                    "result": None
                    if fix.result is None
                    else ("passed" if fix.result.passed else "failed")
                    + f" ({fix.result.defective} of {fix.result.trial_pieces} defective)",
                }
                for fix in incident.fixes
            ],
            "note": "If the supervisor asked to release, remove the hold or restart the "
            "machine, call propose_release now and say its answer.",
        }

    async def propose_fix(
        self,
        fix: str,
        trial_pieces: int,
        allowed_defects: int,
        tool_context: ToolContext,
        machine: str = "",
    ) -> dict:
        """Proposes a fix for the machine's open incident, with its success
        criteria agreed now: how many trial pieces to run and how many may still be defective.
        Draft only. Read back the fix and the criteria, then ask for confirmation.

        Args:
            fix: What will be done, in the supervisor's words, e.g. "reduce cutting load".
            trial_pieces: Pieces to run after the fix to check it, usually 10.
            allowed_defects: Defective pieces still acceptable in the trial, usually 0.
            machine: Machine ID, e.g. "CNC-3". Leave empty if the supervisor did not name one.
        """
        try:
            machine = await self._machine(machine)
        except MachineUnclear as exc:
            return {"ok": False, "message": str(exc)}
        result = await self._desk.propose_fix(
            _session_id(tool_context), machine, fix, trial_pieces, allowed_defects, ""
        )
        return self._proposal(result.ok, result.message, result.action)

    async def report_trial_result(
        self,
        trial_pieces: int,
        defective_pieces: int,
        tool_context: ToolContext,
        machine: str = "",
    ) -> dict:
        """Proposes recording the trial run after a fix. Draft only; once confirmed, FloorVox's
        verifier checks it against the agreed criteria and closes or reopens the incident.

        Args:
            trial_pieces: How many pieces were run, e.g. 10.
            defective_pieces: How many of them still had the defect, e.g. 3.
            machine: Machine ID, e.g. "CNC-3". Leave empty if the supervisor did not name one.
        """
        try:
            machine = await self._machine(machine)
        except MachineUnclear as exc:
            return {"ok": False, "message": str(exc)}
        result = await self._desk.propose_verification(
            _session_id(tool_context), machine, trial_pieces, defective_pieces
        )
        return self._proposal(result.ok, result.message, result.action)

    async def propose_release(
        self, tool_context: ToolContext, machine: str = "", batch: str = ""
    ) -> dict:
        """Proposes releasing a held batch back to Finished Goods and restarting the machine.
        Call it for EVERY request to release, remove a hold ("hold hatao") or restart a
        machine, even when you expect a refusal: the refusal cites the plant's rule and says
        what to offer. Allowed only after a fix passed verification. Draft only.

        Args:
            machine: Machine ID, e.g. "CNC-3". Leave empty if the supervisor did not name one.
            batch: Batch number, e.g. "B-217". Leave empty to use the incident's batch.
        """
        try:
            machine = await self._machine(machine)
        except MachineUnclear as exc:
            return {"ok": False, "message": str(exc)}
        if not batch.strip():
            latest = next(
                (i for i in await self._incidents.recent(50) if i.machine == machine), None
            )
            batch = (latest.batch if latest else None) or ""
        result = await self._desk.propose_release(
            _session_id(tool_context), machine, batch.strip().upper()
        )
        return self._proposal(result.ok, result.message, result.action)

    async def _machine(self, machine: str) -> str:
        if self._incidents is None:
            if not machine.strip():
                raise MachineUnclear("Ask which machine.")
            return machine.strip().upper()
        return await self._incidents.resolve_machine(machine)

    async def confirm_action(self, action_id: str, tool_context: ToolContext) -> dict:
        """Commits a proposed action. Call only right after the supervisor clearly said yes
        (haan / ha / ji / sahi / બરાબર) to its read-back. FloorVox checks their words itself.

        Args:
            action_id: The action_id returned by the proposing tool.
        """
        session = _session_id(tool_context)
        action = await self._desk.get(action_id)
        if action is None:
            return {"ok": False, "message": f"No action {action_id}."}
        verdict, heard = (None, "")
        if session:
            verdict, heard = await self._consent.wait_for_answer(session, action.proposed_at)
        if verdict is not True:
            return {
                "ok": False,
                "message": "The supervisor's yes was not heard clearly. Nothing was changed. "
                "Read back read_back again, word for word, then ask them to say haan or tap "
                "HAAN on the screen.",
                "read_back": action.read_back,
                "heard": heard,
            }
        try:
            action = await self._desk.confirm(action_id, "supervisor (voice)", heard)
        except ActionError as exc:
            return {"ok": False, "message": str(exc)}
        reply = await self._with_incident(self._decision(action), action)
        reply = await self._with_next_step(reply, action, session)
        return await self._with_safety(reply, action)

    async def cancel_action(self, action_id: str, tool_context: ToolContext) -> dict:
        """Cancels a proposed action when the supervisor says no (nahi / ના). The draft is deleted.

        Args:
            action_id: The action_id returned by the proposing tool.
        """
        session = _session_id(tool_context)
        proposal = await self._desk.get(action_id)
        heard = self._consent.answer(session, proposal.proposed_at) if session and proposal else ""
        try:
            action = await self._desk.discard(action_id, "supervisor (voice)", heard)
        except ActionError as exc:
            return {"ok": False, "message": str(exc)}
        return self._decision(action)

    async def undo_action(self, action_id: str, tool_context: ToolContext) -> dict:
        """Undoes a committed action, within the plant's undo window, when the supervisor asks.

        Args:
            action_id: The action_id of the committed action.
        """
        try:
            action = await self._desk.start_undo(action_id, "supervisor (voice)")
        except ActionError as exc:
            return {"ok": False, "message": str(exc)}
        return {
            "ok": True,
            "action_id": action.id,
            "status": action.status.value,
            "message": "Undo started; the ERP is cancelling it now. Say in a few words that it "
            "is being undone. A [FloorVox] notice will say when it is finished or if it failed.",
        }

    # Helpers

    @staticmethod
    def _proposal(ok: bool, message: str, action: Action | None) -> dict:
        if not ok or action is None:
            return {"ok": False, "message": message}
        return {"ok": True, "message": message, **_brief(action)}

    async def _with_incident(self, reply: dict, action: Action) -> dict:
        """After a trial result, tells the agent what the verifier decided."""
        if not (self._incidents and action.incident_id):
            return reply
        incident = await self._incidents.get(action.incident_id)
        if incident is None:
            return reply
        reply["incident"] = {"id": incident.id, "status": incident.status.value}
        if action.kind == ActionKind.VERIFICATION:
            if incident.status == IncidentStatus.CLOSED:
                held = any(t.status == IncidentStatus.ON_HOLD for t in incident.timeline)
                reply["message"] = "Recorded. The fix met the agreed criteria; the incident is " + (
                    "closed. Offer to release the held batch and restart the machine."
                    if held
                    else "closed. Nothing was held, so there is nothing to release."
                )
            else:
                reply["message"] = (
                    "Recorded. The fix did not meet the agreed criteria; the incident is reopened"
                    + (" and escalated to the plant lead." if incident.escalated else ".")
                    + " Ask what to try next."
                )
        return reply

    async def _with_safety(self, reply: dict, action: Action) -> dict:
        """A fix was agreed, so someone is about to work inside the machine: the lockout steps
        come with the confirmation, read in full the first time in this incident."""
        if not (
            self._before_work
            and action.kind == ActionKind.FIX
            and action.status == ActionStatus.COMMITTED
            and action.incident_id
        ):
            return reply
        safety = await self._before_work(action.incident_id)
        reply.update(safety)
        if safety.get("safety_steps"):
            reply["message"] += (
                " Before the work starts, read every safety_steps entry aloud now, word for "
                "word, in English, exactly as given. This is the only full reading in this "
                "incident. Then ask them to report the trial result."
            )
        else:
            reply["message"] += " Say say_for_safety in one line before the work starts."
        return reply

    async def _with_next_step(self, reply: dict, action: Action, session: str | None) -> dict:
        """Drafts the follow-up the plant's rules call for, so the supervisor hears its
        read-back at once and says one yes to it, instead of "hold karun?" then the read-back
        then a second yes. Rejection above the limit → hold; fix verified on a held batch →
        release. A follow-up that cannot be drafted is left out; the done action stands."""
        if action.status != ActionStatus.COMMITTED:
            return reply
        result = None
        why = ""
        if action.kind == ActionKind.REJECTION and action.details.get("suggest_hold"):
            result = await self._desk.propose_hold(
                session, action.machine, action.batch, action.details.get("hold_reason", "")
            )
            why = "The reject rate is above the plant's limit, so a hold is drafted."
        elif (
            action.kind == ActionKind.VERIFICATION
            and reply.get("incident", {}).get("status") == IncidentStatus.CLOSED.value
            and "release" in reply.get("message", "")
        ):
            incident = await self._incidents.get(action.incident_id)
            result = await self._desk.propose_release(
                session, incident.machine, incident.batch or ""
            )
            why = "The fix passed, so the release of the held batch is drafted."
        if result is None or not result.ok or result.action is None:
            return reply
        reply["next_proposal"] = {"ok": True, **_brief(result.action)}
        done = (
            "Recorded. The fix met the agreed criteria; the incident is closed."
            if action.kind == ActionKind.VERIFICATION
            else reply["message"]
        )
        reply["message"] = (
            f"{done} {why} Say in one sentence why, then read back "
            "next_proposal.read_back and ask once. Its yes goes to confirm_action with "
            "next_proposal.action_id."
        )
        return reply

    @staticmethod
    def _decision(action: Action) -> dict:
        messages = {
            "committed": "Done.",
            "needs_approval": "Sent to the plant lead for approval.",
            "discarded": "Cancelled; nothing was changed.",
            "undone": "Undone in the ERP.",
            "failed": f"The ERP refused: {action.error}. Nothing was changed.",
        }
        return {
            "ok": action.status.value != "failed",
            "status": action.status.value,
            "message": messages.get(action.status.value, action.status.value),
            "action_id": action.id,
        }

    @staticmethod
    def _resolve_item(query: str) -> str | None:
        words = {w for w in query.lower().replace("-", " ").split() if len(w) > 2}
        for item in ITEMS:
            if query.strip().upper() == item.code:
                return item.code
        for item in ITEMS:
            if words & set(item.name.lower().replace(",", " ").split()):
                return item.code
        return None
