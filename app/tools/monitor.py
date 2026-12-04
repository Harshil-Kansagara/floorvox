"""Watches every tool call the agent makes: logs it, turns unexpected errors into a reply, and
records it on the action it led to, so the action log shows each step behind a decision.

Registered as ADK tool callbacks, so the tools themselves keep their exact signatures (which
ADK turns into the tool schema Gemini sees).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from app.models.actions import TraceStep

logger = logging.getLogger("floorvox.tools")

TraceSink = Callable[[str, list[TraceStep]], Awaitable[None]]
MAX_PENDING = 8
MAX_SESSIONS = 200


class ToolCallMonitor:
    def __init__(
        self,
        trace_sink: TraceSink | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sink = trace_sink
        self._now = clock
        self._started: dict[str, tuple[float, datetime]] = {}
        self._pending: dict[str, list[TraceStep]] = {}

    @staticmethod
    def _key(tool, tool_context) -> str:
        return str(getattr(tool_context, "function_call_id", None) or id(tool_context)) + tool.name

    @staticmethod
    def _session(tool_context) -> str:
        session = getattr(tool_context, "session", None)
        return str(getattr(session, "id", "") or "")

    async def before(self, tool, args: dict[str, Any], tool_context) -> None:
        self._started[self._key(tool, tool_context)] = (time.perf_counter(), self._now())
        return None

    async def after(self, tool, args: dict[str, Any], tool_context, tool_response) -> None:
        started, started_at = self._started.pop(
            self._key(tool, tool_context), (time.perf_counter(), self._now())
        )
        result = tool_response if isinstance(tool_response, dict) else {}
        ok = bool(result.get("ok", result.get("found", True)))
        ms = int((time.perf_counter() - started) * 1000)
        fields = {"tool": tool.name, "ok": ok, "ms": ms}
        if not ok:
            fields["message"] = str(result.get("message", ""))[:200]
        logger.info("tool", extra={"fields": fields})
        step = TraceStep(kind="tool", name=tool.name, started_at=started_at, ms=ms, ok=ok)
        await self._record(self._session(tool_context), step, result.get("action_id"))
        return None  # keep the tool's own response

    async def on_error(self, tool, args: dict[str, Any], tool_context, error: Exception) -> dict:
        self._started.pop(self._key(tool, tool_context), None)
        logger.error(
            "tool failed: %s", error, exc_info=error, extra={"fields": {"tool": tool.name}}
        )
        # Without this the agent tends to say it "cannot access the ERP" at all.
        return {"ok": False, "message": f"The ERP did not respond properly ({error}). Try again."}

    async def _record(self, session: str, step: TraceStep, action_id: str | None) -> None:
        """Lookups (plant_overview, lookup_sop, …) wait in the session's buffer; the next tool
        call that touches an action takes them with it."""
        if action_id and self._sink:
            steps = [*self._pending.pop(session, []), step]
            try:
                await self._sink(action_id, steps)
            except Exception:  # the trace is a convenience: never fail the tool call for it
                logger.warning("could not record trace", exc_info=True)
            return
        pending = self._pending.setdefault(session, [])
        pending.append(step)
        del pending[:-MAX_PENDING]
        if len(self._pending) > MAX_SESSIONS:
            self._pending.pop(next(iter(self._pending)))
