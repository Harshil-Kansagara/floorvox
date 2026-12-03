"""Exercises the probe against a fake Live session built from real google-genai types."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

from google.genai import types

from scripts import platform_check as pc


class FakeSession:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_realtime_input(self, **kwargs) -> None:
        self.sent.append(kwargs)

    async def receive(self):
        yield types.LiveServerMessage(
            server_content=types.LiveServerContent(
                output_transcription=types.Transcription(text="45 reject, hold karun?"),
                model_turn=types.Content(
                    parts=[
                        types.Part(
                            inline_data=types.Blob(data=b"\x00\x01" * 2400, mime_type="audio/pcm")
                        )
                    ]
                ),
            )
        )
        yield types.LiveServerMessage(server_content=types.LiveServerContent(turn_complete=True))


class FakeFactory:
    def __init__(self) -> None:
        self.session = FakeSession()

    def create(self, location: str):
        session = self.session

        @asynccontextmanager
        async def connect(model, config):
            yield session

        return SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=connect)))


async def test_live_probe_records_audio_and_transcript(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "OUT_DIR", tmp_path)
    factory = FakeFactory()
    result = await pc.LiveProbe(factory).run("connect", "gemini-3.8-live", "us-central1", text="hi")
    assert result.ok, result.error
    assert result.transcript == "45 reject, hold karun?"
    assert result.first_audio_ms is not None
    assert (tmp_path / "connect_gemini-3.8-live_us-central1.wav").exists()
    assert factory.session.sent == [{"text": "hi"}]


def test_recommendation_uses_median_not_single_fastest_sample() -> None:
    check = pc.PlatformCheck.__new__(pc.PlatformCheck)
    check.results = [
        pc.ProbeResult("connect", "gemini-3.8-live", "asia-south1", True, first_audio_ms=ms)
        for ms in (513, 3460, 621)
    ] + [
        pc.ProbeResult("connect", "gemini-3.8-live", "us-central1", True, first_audio_ms=ms)
        for ms in (400, 1379, 2854)
    ]
    assert check._live_medians()[("gemini-3.8-live", "asia-south1")] == 621
    assert check._best_live() == ("gemini-3.8-live", "asia-south1")
