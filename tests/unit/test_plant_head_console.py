"""The console's "Ask FloorVox" panel: the Cloud Run app asks the deployed plant head's agent."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.plant_head_remote import AgentEvents, PlantHeadAgentError, RemotePlantHeadAgent
from app.core.application import FloorVoxApplication
from app.core.config import Settings
from app.erp.memory import InMemoryErpGateway

RESOURCE = "projects/floorvox/locations/asia-south1/reasoningEngines/42"


class FixedToken:
    async def token(self) -> str:
        return "t0ken"


def sse(*events: dict) -> str:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events)


TOOL_CALL = {
    "author": "plant_head_agent",
    "content": {
        "parts": [
            {"text": "Let me check."},
            {"function_call": {"name": "incident_history", "args": {"machine": "CNC-3"}}},
        ]
    },
}
TOOL_RESULT = {"content": {"parts": [{"function_response": {"name": "incident_history"}}]}}
ANSWER = {
    "content": {
        "parts": [{"text": "On **CNC-3**, chatter marks recur "}, {"text": "(INC-7EA2B3)."}]
    }
}


def agent(handler) -> RemotePlantHeadAgent:
    ticks = iter([10.0, 13.4])
    return RemotePlantHeadAgent(
        RESOURCE,
        tokens=FixedToken(),
        transport=httpx.MockTransport(handler),
        clock=lambda: next(ticks),
    )


async def test_asks_the_deployed_agent_and_returns_the_answer_and_tools() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, text=sse(TOOL_CALL, TOOL_RESULT, ANSWER))

    answer = await agent(handler).ask("What keeps failing on CNC-3?")

    assert seen["url"] == (
        f"https://asia-south1-aiplatform.googleapis.com/v1beta1/{RESOURCE}:streamQuery?alt=sse"
    )
    assert seen["auth"] == "Bearer t0ken"
    assert seen["body"] == {
        "class_method": "stream_query",
        "input": {"user_id": "console", "message": "What keeps failing on CNC-3?"},
    }
    assert answer.answer == "On **CNC-3**, chatter marks recur (INC-7EA2B3)."  # not "Let me check."
    assert [(t.name, t.args) for t in answer.tools] == [("incident_history", {"machine": "CNC-3"})]
    assert answer.seconds == 3.4


async def test_plain_newline_delimited_events_are_read_too() -> None:
    body = "\n".join(json.dumps(e) for e in (TOOL_CALL, ANSWER))
    answer = await agent(lambda r: httpx.Response(200, text=body)).ask("q")
    assert answer.answer.startswith("On **CNC-3**")


async def test_refusals_and_error_frames_become_agent_errors() -> None:
    with pytest.raises(PlantHeadAgentError, match="403"):
        await agent(lambda r: httpx.Response(403, text="PERMISSION_DENIED")).ask("q")
    error = sse({"errorCode": 500, "errorMessage": "tool crashed"})
    with pytest.raises(PlantHeadAgentError, match="tool crashed"):
        await agent(lambda r: httpx.Response(200, text=error)).ask("q")
    with pytest.raises(PlantHeadAgentError, match="no answer"):
        await agent(lambda r: httpx.Response(200, text=sse(TOOL_CALL))).ask("q")


def test_thoughts_are_not_part_of_the_answer() -> None:
    events = [{"content": {"parts": [{"text": "planning", "thought": True}, {"text": "Done."}]}}]
    assert AgentEvents.read(events)[0] == "Done."


def test_not_deployed_means_unavailable() -> None:
    missing = RemotePlantHeadAgent("", tokens=FixedToken())
    assert not missing.available
    with pytest.raises(PlantHeadAgentError, match="PLANT_HEAD_AGENT_RESOURCE"):
        missing.url()


def console(plant_head: RemotePlantHeadAgent) -> TestClient:
    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"), erp=InMemoryErpGateway(), plant_head=plant_head
    )
    return TestClient(app.build())


def test_console_api_reports_status_and_answers() -> None:
    client = console(agent(lambda r: httpx.Response(200, text=sse(TOOL_CALL, ANSWER))))
    assert client.get("/api/plant-head/status").json() == {
        "available": True,
        "location": "asia-south1",
    }
    body = client.post("/api/plant-head/ask", json={"question": " What keeps failing? "}).json()
    assert body["question"] == "What keeps failing?"
    assert body["tools"][0]["name"] == "incident_history"


def test_console_api_without_the_agent_or_with_a_failure() -> None:
    client = console(RemotePlantHeadAgent("", tokens=FixedToken()))
    assert client.get("/api/plant-head/status").json()["available"] is False
    assert client.post("/api/plant-head/ask", json={"question": "q"}).status_code == 503

    failing = console(agent(lambda r: httpx.Response(403, text="denied")))
    response = failing.post("/api/plant-head/ask", json={"question": "q"})
    assert response.status_code == 502
    assert "403" in response.json()["detail"]
    assert failing.post("/api/plant-head/ask", json={"question": ""}).status_code == 422


def test_the_console_has_the_ask_panel() -> None:
    page = console(RemotePlantHeadAgent("", tokens=FixedToken())).get("/console.html").text
    assert 'id="ask-card"' in page and 'id="ask-form"' in page
