from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable, Iterable
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.models.plant_head import PlantHeadAnswer, ToolUse

logger = logging.getLogger("floorvox.plant_head")


class PlantHeadAgentError(RuntimeError):
    """The agent could not answer (not deployed, no permission, or it failed)."""


class TokenSource(Protocol):
    async def token(self) -> str: ...


class GoogleTokenSource:
    """Access tokens from Application Default Credentials (the Cloud Run service account)."""

    SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

    def __init__(self) -> None:
        self._credentials = None

    async def token(self) -> str:
        return await asyncio.to_thread(self._fresh_token)

    def _fresh_token(self) -> str:
        import google.auth
        import google.auth.transport.requests

        if self._credentials is None:
            self._credentials, _ = google.auth.default(scopes=self.SCOPES)
        if not self._credentials.valid:
            self._credentials.refresh(google.auth.transport.requests.Request())
        return self._credentials.token


class AgentEvents:
    """Reads the events the deployed ADK agent streams back: the tools it called and the
    final answer (the text after its last tool call)."""

    @staticmethod
    def parse(body: str) -> list[Any]:
        events = []
        for line in body.splitlines():
            line = line.strip().removeprefix("data:").strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("Unreadable agent event", extra={"fields": {"line": line[:200]}})
        return events

    @staticmethod
    def read(events: Iterable[Any]) -> tuple[str, list[ToolUse]]:
        tools: list[ToolUse] = []
        texts: list[str] = []
        for event in events:
            if not isinstance(event, dict):
                continue
            if "errorCode" in event or "error" in event:
                detail = event.get("errorMessage") or event.get("message") or event.get("error")
                raise PlantHeadAgentError(f"The agent failed: {detail}")
            for part in (event.get("content") or {}).get("parts") or []:
                call = part.get("function_call") or part.get("functionCall")
                if call:
                    tools.append(ToolUse(name=call.get("name", ""), args=call.get("args") or {}))
                    texts = []  # anything said before a tool call was not the answer
                elif part.get("text") and not part.get("thought"):
                    texts.append(part["text"])
        return "".join(texts).strip(), tools


class RemotePlantHeadAgent:
    API_VERSION = "v1beta1"
    TIMEOUT_S = 90.0  # the first question after a while opens Firestore and search connections
    USER_ID = "console"

    def __init__(
        self,
        resource: str,
        tokens: TokenSource | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._resource = resource.strip()
        self._tokens = tokens or GoogleTokenSource()
        self._transport = transport
        self._clock = clock

    @classmethod
    def from_settings(cls, settings: Settings) -> RemotePlantHeadAgent:
        return cls(settings.plant_head_agent_resource)

    @property
    def available(self) -> bool:
        return bool(self._resource)

    @property
    def location(self) -> str:
        match = re.search(r"/locations/([^/]+)/", self._resource)
        return match.group(1) if match else ""

    def url(self) -> str:
        if not self.available or not self.location:
            raise PlantHeadAgentError(
                "The plant head's agent is not deployed here "
                "(PLANT_HEAD_AGENT_RESOURCE is not set)."
            )
        return (
            f"https://{self.location}-aiplatform.googleapis.com/{self.API_VERSION}/"
            f"{self._resource}:streamQuery?alt=sse"
        )

    async def ask(self, question: str) -> PlantHeadAnswer:
        url = self.url()
        body = {
            "class_method": "stream_query",
            "input": {"user_id": self.USER_ID, "message": question},
        }
        headers = {"Authorization": f"Bearer {await self._tokens.token()}"}
        started = self._clock()
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self.TIMEOUT_S
            ) as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as error:
            raise PlantHeadAgentError(f"Could not reach the agent: {error}") from error
        if response.status_code >= 400:
            raise PlantHeadAgentError(
                f"The agent refused the request ({response.status_code}): {response.text[:300]}"
            )
        answer, tools = AgentEvents.read(AgentEvents.parse(response.text))
        seconds = round(self._clock() - started, 1)
        logger.info(
            "Plant head's agent answered",
            extra={"fields": {"seconds": seconds, "tools": [t.name for t in tools]}},
        )
        if not answer:
            raise PlantHeadAgentError("The agent returned no answer.")
        return PlantHeadAnswer(question=question, answer=answer, tools=tools, seconds=seconds)
