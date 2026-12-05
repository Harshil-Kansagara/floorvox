from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, HTTPException

from app.actions.desk import ActionDesk, ActionError
from app.models.actions import Action, ActionDecision

class ActionsController:
    """GET /api/actions and POST /api/actions/{id}/{confirm|discard|undo|approve|reject}."""

    def __init__(
        self, desk: ActionDesk, settle: Callable[[], Awaitable[None]] | None = None
    ) -> None:
        self._desk = desk
        self._settle = settle
        self.router = APIRouter(prefix="/api/actions", tags=["actions"])
        self.router.add_api_route("", self.recent, methods=["GET"])
        for name in ("confirm", "discard", "undo", "approve", "reject"):
            self.router.add_api_route(
                f"/{{action_id}}/{name}", getattr(self, name), methods=["POST"]
            )
    
    async def recent(self, limit: int = 100) -> list[Action]:
        return await self._desk.recent(min(limit, 500))
    
    async def confirm(self, action_id: str, decision: ActionDecision | None = None) -> Action:
        # A tap on HAAN is an explicit yes; it is recorded as such in the log.
        return await self._apply(self._desk.confirm(action_id, self._by(decision), "tap: HAAN"))
    
    async def discard(self, action_id: str, decision: ActionDecision | None = None) -> Action:
        return await self._apply(self._desk.discard(action_id, self._by(decision), "tap: NAHI"))

    async def undo(self, action_id: str, decision: ActionDecision | None = None) -> Action:
        return await self._apply(self._desk.undo(action_id, self._by(decision)))

    async def approve(self, action_id: str, decision: ActionDecision | None = None) -> Action:
        return await self._apply(self._desk.approve(action_id, self._by(decision, "plant lead")))

    async def reject(self, action_id: str, decision: ActionDecision | None = None) -> Action:
        return await self._apply(
            self._desk.reject_approval(action_id, self._by(decision, "plant lead"))
        )
    
    @staticmethod
    def _by(decision: ActionDecision | None, default: str = "supervisor (tap)") -> str:
        return decision.by if decision and decision.by else default

    async def _apply(self, operation) -> Action:
        try:
            action = await operation
        except ActionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if self._settle:
            await self._settle()
        return action
