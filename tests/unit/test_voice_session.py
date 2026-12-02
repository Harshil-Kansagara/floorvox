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

    async def stream(self, queue: LiveRequestQueue, user_id: str):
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
    settings = Settings(app_env="test", google_cloud_project="test-project")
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
        assert ws.receive_json() == {"type": "ready"}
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
