"""Runs the floor agent over a live, bidirectional Gemini session (ADK `run_live`)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Protocol

from google.adk.agents import Agent, LiveRequestQueue
from google.adk.events import Event
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from app.voice.live_config import LiveRunConfigFactory

APP_NAME = "floorvox"


class LiveAgentRunner(Protocol):
    """What a voice session needs: feed a request queue, receive agent events."""

    def stream(
        self, queue: LiveRequestQueue, user_id: str, session_id: str
    ) -> AsyncIterator[Event]: ...


class AdkLiveRunner:
    """Production runner: one ADK Runner shared by all connections, one session per connection.

    Conversation sessions are kept in memory for now; work records go to Firestore and the ERP
    in later steps, so nothing durable is lost when an instance restarts.
    """

    def __init__(self, agent: Agent, run_config: LiveRunConfigFactory) -> None:
        self._sessions = InMemorySessionService()
        self._runner = Runner(app_name=APP_NAME, agent=agent, session_service=self._sessions)
        self._run_config = run_config

    async def stream(
        self, queue: LiveRequestQueue, user_id: str, session_id: str
    ) -> AsyncIterator[Event]:
        # The voice session chooses the id, so tools can match ADK's session to the browser's.
        session = await self._sessions.create_session(
            app_name=APP_NAME, user_id=user_id, session_id=session_id
        )
        try:
            async for event in self._runner.run_live(
                user_id=user_id,
                session_id=session.id,
                live_request_queue=queue,
                run_config=self._run_config.build(),
            ):
                yield event
        finally:
            await self._sessions.delete_session(
                app_name=APP_NAME, user_id=user_id, session_id=session.id
            )
