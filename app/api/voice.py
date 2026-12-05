from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from app.actions.events import ActionEvents
from app.models.latency import LatencySummary
from app.policy.consent import ConsentTracker
from app.voice.latency import LatencyRecorder
from app.voice.runner import LiveAgentRunner
from app.voice.session import VoiceSession

logger = logging.getLogger("floorvox.voice")


class VoiceController:
    """Exposes WS /ws/voice: one WebSocket per supervisor conversation."""

    def __init__(
        self,
        runner: LiveAgentRunner,
        recorder: LatencyRecorder,
        consent: ConsentTracker,
        events: ActionEvents,
        on_open: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._runner = runner
        self._recorder = recorder
        self._consent = consent
        self._events = events
        self._on_open = on_open
        self._background: set[asyncio.Task] = set()
        self.router = APIRouter(tags=["voice"])
        self.router.add_api_websocket_route("/ws/voice", self.voice)

    async def voice(self, websocket: WebSocket) -> None:
        await websocket.accept()
        logger.info("Voice session opened")
        if self._on_open:
            task = asyncio.create_task(self._on_open())
            self._background.add(task)
            task.add_done_callback(self._background.discard)
        try:
            await VoiceSession(
                websocket, self._runner, self._recorder, self._consent, self._events
            ).run()
        except WebSocketDisconnect:
            pass
        finally:
            if websocket.client_state == WebSocketState.CONNECTED:
                with contextlib.suppress(Exception):
                    await websocket.close()
            logger.info("Voice session closed")


class MetricsController:
    """Exposes GET /api/metrics/latency: p50/p95 of recent turns on this instance."""

    def __init__(self, recorder: LatencyRecorder) -> None:
        self._recorder = recorder
        self.router = APIRouter(prefix="/api/metrics", tags=["metrics"])
        self.router.add_api_route("/latency", self.latency, methods=["GET"])

    def latency(self) -> LatencySummary:
        return self._recorder.summary()
