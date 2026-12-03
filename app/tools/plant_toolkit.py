import asyncio

from google.adk.tools import ToolContext

from app.actions.desk import ActionDesk, ActionError
from app.erp.demo_plant import ITEMS
from app.erp.gateway import ErpError, ErpGateway
from app.models.actions import Action
from app.policy.consent import ConsentTracker

from google.adk.tools import ToolContext

from app.actions.desk import ActionDesk, ActionError
from app.erp.demo_plant import ITEMS
from app.erp.gateway import ErpError, ErpGateway
from app.models.actions import Action
from app.policy.consent import ConsentTracker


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

    def __init__(self, desk: ActionDesk, erp: ErpGateway, consent: ConsentTracker) -> None:
        self._desk = desk
        self._erp = erp
        self._consent = consent
    
    def tools(self) -> list:
        return [
            self.plant_overview,
            self.check_spare_stock,
            self.report_rejection,
            self.propose_hold,
            self.request_spare_part,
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
            info = await self._erp.item_info(code)
            levels = await self._erp.stock_levels(code)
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
        self, machine: str, batch: str, quantity: int, defect: str, tool_context: ToolContext
    ) -> dict:
        """Proposes recording rejected pieces. Creates a draft only; nothing changes yet.

        Call when the supervisor reports rejected pieces and machine, batch and quantity are all
        known. Then read back `read_back` and ask for confirmation.

        Args:
            machine: Machine ID as spoken, e.g. "CNC-3".
            batch: Batch number, e.g. "B-217".
            quantity: Number of rejected pieces; the corrected number if it was corrected.
            defect: The defect in the supervisor's words, e.g. "chatter marks".
        """
        result = await self._desk.propose_rejection(
            _session_id(tool_context), machine.upper(), batch.upper(), quantity, defect
        )
        return self._proposal(result.ok, result.message, result.action)
    
    async def propose_hold(
        self, machine: str, batch: str, reason: str, tool_context: ToolContext
    ) -> dict:
        """Proposes holding a batch (moved to quarantine) and stopping its machine. Draft only.

        Args:
            machine: Machine ID, e.g. "CNC-3".
            batch: Batch number, e.g. "B-217".
            reason: Short reason, e.g. "reject rate 15% above 5% limit".
        """
        result = await self._desk.propose_hold(
            _session_id(tool_context), machine.upper(), batch.upper(), reason
        )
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
                "message": "The supervisor's yes was not heard clearly. Ask them to say haan, "
                "or tap HAAN on the screen. Nothing was changed.",
                "heard": heard,
            }
        try:
            action = await self._desk.confirm(action_id, "supervisor (voice)", heard)
        except ActionError as exc:
            return {"ok": False, "message": str(exc)}
        return self._decision(action)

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
        """Undoes a committed action (within 2 minutes) when the supervisor asks to undo it.

        Args:
            action_id: The action_id of the committed action.
        """
        try:
            action = await self._desk.undo(action_id, "supervisor (voice)")
        except ActionError as exc:
            return {"ok": False, "message": str(exc)}
        return self._decision(action)
    
    # Helpers
    
    @staticmethod
    def _proposal(ok: bool, message: str, action: Action | None) -> dict:
        if not ok or action is None:
            return {"ok": False, "message": message}
        return {"ok": True, "message": message, **_brief(action)}

    @staticmethod
    def _decision(action: Action) -> dict:
        messages = {
            "committed": "Done in the ERP.",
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