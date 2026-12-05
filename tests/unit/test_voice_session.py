"""Drives the /ws/voice endpoint end to end with a fake agent runner (no Google Cloud calls)."""

import asyncio
import json

from fastapi.testclient import TestClient
from google.adk.agents import LiveRequestQueue
from google.adk.events import Event
from google.genai import types

from app.core.application import FloorVoxApplication
from app.core.config import Settings

SPEECH = b"\x10\x27" * 640  # one loud 40 ms chunk (sample value 10000)
REPLY = b"\x01\x00" * 2400


class FakeRunner:
    """Waits for the supervisor's audio, then replies like Gemini Live would."""

    def __init__(self) -> None:
        self.received: list[types.Blob] = []
        self.texts: list[str] = []

    async def stream(self, queue: LiveRequestQueue, user_id: str, session_id: str):
        request = await queue.get()
        if request.content:
            self.texts.append(request.content.parts[0].text)
        else:
            self.received.append(request.blob)
            yield Event(
                author="floor_agent",
                voice_activity=types.VoiceActivity(
                    voice_activity_type=types.VoiceActivityType.ACTIVITY_END, audio_offset="0.04s"
                ),
            )
            yield Event(
                author="floor_agent",
                input_transcription=types.Transcription(text="CNC-3 pe 45 reject", finished=True),
            )
        await asyncio.sleep(0.05)
        yield Event(
            author="floor_agent",
            output_transcription=types.Transcription(text="CNC-3, 45 reject. Sahi hai?"),
            content=types.Content(
                role="model",
                parts=[types.Part(inline_data=types.Blob(data=REPLY, mime_type="audio/pcm"))],
            ),
        )
        yield Event(author="floor_agent", turn_complete=True)
        # End the session after one turn, so each test finishes deterministically.


def make_client(runner: FakeRunner) -> TestClient:
    settings = Settings(_env_file=None, app_env="test", google_cloud_project="test-project")
    return TestClient(FloorVoxApplication(settings, live_runner=runner).build())


def receive_until_session_end(ws) -> tuple[list[dict], list[bytes]]:
    events, audio = [], []
    while True:
        message = ws.receive()
        if message.get("bytes"):
            audio.append(message["bytes"])
            continue
        event = json.loads(message["text"])
        events.append(event)
        if event["type"] in ("error", "session_end"):
            return events, audio


def test_voice_turn_streams_reply_and_measures_latency() -> None:
    runner = FakeRunner()
    client = make_client(runner)
    with client.websocket_connect("/ws/voice") as ws:
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(SPEECH)
        events, audio = receive_until_session_end(ws)

    types_seen = [e["type"] for e in events]
    assert types_seen == ["heard", "latency", "said", "turn_complete", "session_end"]
    assert events[0]["text"] == "CNC-3 pe 45 reject"
    latency = events[1]
    assert latency["source"] == "vad" and 0 <= latency["ms"] < 2000
    assert audio == [REPLY]
    assert runner.received[0].mime_type == "audio/pcm;rate=16000"

    summary = client.get("/api/metrics/latency").json()
    assert summary["count"] == 1 and summary["sources"] == {"vad": 1}


def test_typed_text_is_sent_to_agent() -> None:
    runner = FakeRunner()
    client = make_client(runner)
    with client.websocket_connect("/ws/voice") as ws:
        ws.receive_json()
        ws.send_text(json.dumps({"type": "text", "text": "CNC-3 band hai"}))
        events, _ = receive_until_session_end(ws)
    assert runner.texts == ["CNC-3 band hai"]
    assert next(e for e in events if e["type"] == "latency")["source"] == "text"


class ProposingRunner:
    """Proposes a rejection for its own session, then waits like a live session."""

    def __init__(self, app) -> None:
        self.app = app
        self.received: list = []

    async def stream(self, queue: LiveRequestQueue, user_id: str, session_id: str):
        await self.app.desk.propose_rejection(session_id, "CNC-3", "B-217", 45, "chatter marks")
        while True:
            request = await queue.get()
            if request.close:
                return
            if request.content:
                self.received.append(request.content.parts[0].text)
                yield Event(author="floor_agent", turn_complete=True)
                return  # end the session, so the server finishes before the client closes


def test_proposal_reaches_the_screen_and_tap_is_told_to_the_agent() -> None:
    from app.actions.ledger import InMemoryActionLedger
    from app.erp.memory import InMemoryErpGateway

    settings = Settings(_env_file=None, app_env="test")
    holder = {}
    runner = ProposingRunner(None)
    app = FloorVoxApplication(
        settings, live_runner=runner, erp=InMemoryErpGateway(), ledger=InMemoryActionLedger()
    )
    runner.app = app
    holder["client"] = TestClient(app.build())
    with holder["client"].websocket_connect("/ws/voice") as ws:
        assert ws.receive_json()["type"] == "ready"
        card = ws.receive_json()
        assert card["type"] == "action" and card["action"]["status"] == "proposed"
        action_id = card["action"]["id"]
        holder["client"].post(f"/api/actions/{action_id}/confirm")
        update = ws.receive_json()
        assert update["action"]["status"] == "committed"
        assert ws.receive_json()["type"] == "turn_complete"
        assert ws.receive_json()["type"] == "session_end"
    assert runner.received and runner.received[0].startswith("[FloorVox]")
    assert "supervisor (tap)" in runner.received[0]


def test_background_undo_is_told_to_the_agent_once() -> None:
    from datetime import UTC, datetime

    from app.models.actions import Action, ActionKind, ActionStatus
    from app.voice.session import VoiceSession

    session = VoiceSession.__new__(VoiceSession)
    session._notified = set()
    action = Action(
        id="ACT-1",
        kind=ActionKind.HOLD,
        status=ActionStatus.UNDONE,
        title="Hold: batch B-217 and CNC-3",
        read_back="",
        proposed_at=datetime.now(UTC),
        decided_by="supervisor (voice); undone by supervisor (voice)",
        details={"undo": "done"},
    )
    assert "Undo finished" in session._notice_for_agent(action)
    assert session._notice_for_agent(action) is None  # published again: not repeated
    failed = action.model_copy(
        update={
            "id": "ACT-2",
            "status": ActionStatus.COMMITTED,
            "error": "ERP could not undo: locked",
            "details": {"undo": "failed"},
        }
    )
    assert session._notice_for_agent(failed).startswith("[FloorVox] Undo failed")


async def test_safety_card_from_a_tool_reaches_the_screen() -> None:
    from google.genai import types

    from app.voice.session import VoiceSession

    sent: list[dict] = []

    class Ws:
        async def send_json(self, payload):
            sent.append(payload)

    session = VoiceSession.__new__(VoiceSession)
    session._ws = Ws()
    card = {"title": "Safety steps", "read_aloud": False, "steps": [{"cite": "SOP-MT-02 §2"}]}
    reply = types.FunctionResponse(name="suggest_causes", response={"screen_card": card})
    event = Event(
        author="floor_agent", content=types.Content(parts=[types.Part(function_response=reply)])
    )
    await session._on_event(event)
    assert sent == [{"type": "safety", "card": card}]
