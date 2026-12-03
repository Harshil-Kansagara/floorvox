"""Logs every tool call the agent makes, and turns unexpected tool errors into a reply.

Registered as ADK tool callbacks, so the tools themselves keep their exact signatures (which
ADK turns into the tool schema Gemini sees).
"""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger("floorvox.tools")


class ToolCallMonitor:
    def __init__(self) -> None:
        self._started: dict[str, float] = {}

    @staticmethod
    def _key(tool, tool_context) -> str:
        return str(getattr(tool_context, "function_call_id", None) or id(tool_context)) + tool.name

    async def before(self, tool, args: dict[str, Any], tool_context) -> None:
        self._started[self._key(tool, tool_context)] = time.perf_counter()
        return None

    async def after(self, tool, args: dict[str, Any], tool_context, tool_response) -> None:
        started = self._started.pop(self._key(tool, tool_context), time.perf_counter())
        result = tool_response if isinstance(tool_response, dict) else {}
        ok = result.get("ok", result.get("found", True))
        fields = {"tool": tool.name, "ok": ok, "ms": int((time.perf_counter() - started) * 1000)}
        if not ok:
            fields["message"] = str(result.get("message", ""))[:200]
        logger.info("tool", extra={"fields": fields})
        return None  # keep the tool's own response

    async def on_error(self, tool, args: dict[str, Any], tool_context, error: Exception) -> dict:
        self._started.pop(self._key(tool, tool_context), None)
        logger.error(
            "tool failed: %s", error, exc_info=error, extra={"fields": {"tool": tool.name}}
        )
        # Without this the agent tends to say it "cannot access the ERP" at all.
        return {"ok": False, "message": f"The ERP did not respond properly ({error}). Try again."}
