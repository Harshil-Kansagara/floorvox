from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

from google import genai
from google.genai import types

from app.core.config import ENV_FILE, get_settings

LIVE_MODELS = ["gemini-3.8-live", "gemini-live-2.5-flash-native-audio"]
TEXT_MODELS = ["gemini-3.8-flash", "gemini-2.5-flash"]
LOCATIONS = ["asia-south1", "us-central1", "global"]
OUT_DIR = Path("spike_out")
PROBE_TIMEOUT_S = 25
IN_RATE, OUT_RATE = 16_000, 24_000

SYSTEM_INSTRUCTION = (
    "You are FloorVox, a voice assistant for supervisors in Indian CNC machine shops. "
    "Keep every reply to one short sentence."
)
LANGUAGE_PROMPTS = {
    "hinglish": "Reply in Hinglish (Hindi and English mixed, Latin script): "
    "confirm that 45 pieces were rejected on batch B-217 and ask if you should hold the batch.",
    "hindi": "Reply in Hindi: confirm that 45 pieces were rejected on batch B-217 "
    "and ask if you should hold the batch.",
    "gujarati": "Reply in Gujarati: confirm that 45 pieces were rejected on batch B-217 "
    "and ask if you should hold the batch.",
}
CUSTOM_VOCABULARY = ["CNC-3", "B-217", "chatter marks", "spindle", "tailstock", "FloorVox"]


@dataclass
class ProbeResult:
    check: str
    model: str
    location: str
    ok: bool
    setup_ms: int | None = None
    first_audio_ms: int | None = None
    transcript: str = ""
    input_transcript: str = ""
    audio_file: str = ""
    error: str = ""
    extra: dict = field(default_factory=dict)


class GeminiClientFactory:
    """Creates Vertex AI (Gemini Enterprise Agent Platform) clients per location."""

    def __init__(self, project: str) -> None:
        if not project:
            raise SystemExit(
                "GOOGLE_CLOUD_PROJECT is empty. Expected it in "
                f"{ENV_FILE} (exists: {ENV_FILE.is_file()}). An empty GOOGLE_CLOUD_PROJECT "
                "environment variable also overrides .env."
            )
        self._project = project

    def create(self, location: str) -> genai.Client:
        return genai.Client(enterprise=True, project=self._project, location=location)


class LiveProbe:
    """Opens one Live session, sends text or audio, and records the spoken reply."""

    def __init__(self, factory: GeminiClientFactory) -> None:
        self._factory = factory

    @staticmethod
    def _config() -> types.LiveConnectConfig:
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=SYSTEM_INSTRUCTION,
            input_audio_transcription=types.AudioTranscriptionConfig(
                custom_vocabulary=CUSTOM_VOCABULARY
            ),
            output_audio_transcription=types.AudioTranscriptionConfig(),
        )

    async def run(
        self,
        check: str,
        model: str,
        location: str,
        text: str | None = None,
        wav_path: Path | None = None,
    ) -> ProbeResult:
        result = ProbeResult(check=check, model=model, location=location, ok=False)
        try:
            await asyncio.wait_for(self._session(result, text, wav_path), timeout=PROBE_TIMEOUT_S)
        except TimeoutError:
            result.error = f"timed out after {PROBE_TIMEOUT_S}s"
        except Exception as exc:  # noqa: BLE001 - a probe must report every failure
            result.error = f"{type(exc).__name__}: {exc}"[:300]
        return result

    async def _session(self, result: ProbeResult, text: str | None, wav: Path | None) -> None:
        client = self._factory.create(result.location)
        started = time.perf_counter()
        async with client.aio.live.connect(model=result.model, config=self._config()) as session:
            result.setup_ms = int((time.perf_counter() - started) * 1000)
            if wav:
                await self._send_wav(session, wav)
            else:
                await session.send_realtime_input(text=text)
            # Latency is measured from the end of the input (last audio chunk or the text), so a
            # long recording does not inflate it. This approximates end of speech -> first audio.
            sent_at = time.perf_counter()
            audio = bytearray()
            async for message in session.receive():
                content = message.server_content
                if not content:
                    continue
                if content.input_transcription and content.input_transcription.text:
                    result.input_transcript += content.input_transcription.text
                if content.output_transcription and content.output_transcription.text:
                    result.transcript += content.output_transcription.text
                if content.model_turn:
                    for part in content.model_turn.parts or []:
                        if part.inline_data and part.inline_data.data:
                            if result.first_audio_ms is None:
                                result.first_audio_ms = int((time.perf_counter() - sent_at) * 1000)
                            audio.extend(part.inline_data.data)
                if content.turn_complete and audio:
                    break
        result.ok = bool(audio)
        if audio:
            result.audio_file = self._save(result, bytes(audio))
        else:
            result.error = result.error or "connected but no audio returned"

    @staticmethod
    async def _send_wav(session, wav: Path) -> None:
        with wave.open(str(wav), "rb") as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (IN_RATE, 1, 2):
                raise ValueError("WAV must be 16 kHz mono 16-bit (see ffmpeg command above)")
            frames_per_chunk = IN_RATE // 10  # 100 ms chunks, as the Live API expects
            while chunk := w.readframes(frames_per_chunk):
                await session.send_realtime_input(
                    audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={IN_RATE}")
                )
                await asyncio.sleep(0.1)  # stream in real time
        await session.send_realtime_input(audio_stream_end=True)

    @staticmethod
    def _save(result: ProbeResult, pcm: bytes) -> str:
        OUT_DIR.mkdir(exist_ok=True)
        path = OUT_DIR / f"{result.check}_{result.model}_{result.location}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(OUT_RATE)
            w.writeframes(pcm)
        return str(path)


class TextModelProbe:
    """Checks which text model answers in which location."""

    def __init__(self, factory: GeminiClientFactory) -> None:
        self._factory = factory

    def run(self, model: str, location: str) -> ProbeResult:
        result = ProbeResult(check="text", model=model, location=location, ok=False)
        try:
            # Keep a reference to the client: a temporary one can be garbage-collected (and its
            # HTTP connection closed) while the request is still in flight.
            client = self._factory.create(location)
            started = time.perf_counter()
            response = client.models.generate_content(
                model=model, contents="Reply with exactly: ok"
            )
            result.first_audio_ms = int((time.perf_counter() - started) * 1000)
            result.transcript = (response.text or "").strip()
            result.ok = bool(result.transcript)
        except Exception as exc:  # noqa: BLE001
            result.error = f"{type(exc).__name__}: {exc}"[:300]
        return result


class PlatformCheck:
    """Runs every probe in order and prints a summary."""

    def __init__(self, project: str, wav: Path | None, repeats: int = 3) -> None:
        factory = GeminiClientFactory(project)
        self._live = LiveProbe(factory)
        self._text = TextModelProbe(factory)
        self._wav = wav
        self._repeats = max(1, repeats)
        self.results: list[ProbeResult] = []

    async def run(self) -> None:
        print(f"1/4 Live connectivity (model x location, {self._repeats} runs each)...")
        for model in LIVE_MODELS:
            for location in LOCATIONS:
                for _ in range(self._repeats):
                    result = await self._live.run(
                        "connect", model, location, text=LANGUAGE_PROMPTS["hinglish"]
                    )
                    self._add(result)
                    if not result.ok:
                        break  # not served here; no point repeating

        best = self._best_live()
        if best is None:
            print("No Live model connected. See errors below.")
        else:
            model, location = best
            print(f"2/4 Language replies with {model} @ {location}...")
            for lang, prompt in LANGUAGE_PROMPTS.items():
                self._add(await self._live.run(f"lang-{lang}", model, location, text=prompt))
            if self._wav:
                with wave.open(str(self._wav), "rb") as w:
                    seconds = w.getnframes() / w.getframerate()
                    fmt = (
                        f"{w.getframerate()} Hz, {w.getnchannels()} ch, {w.getsampwidth() * 8}-bit"
                    )
                print(
                    f"3/4 Streaming your recording to Gemini Live: {self._wav} "
                    f"({seconds:.1f} s, {fmt})"
                )
                self._add(await self._live.run("my-audio", model, location, wav_path=self._wav))
                print(
                    "         note: time to first audio for a recording is measured from the end "
                    "of the file, so trailing silence hides the real end-of-speech latency."
                )
            else:
                print("3/4 Skipped (no --wav recording given)")

        print("4/4 Text models...")
        for model in TEXT_MODELS:
            for location in LOCATIONS:
                self._add(self._text.run(model, location))

        self._report()

    def _add(self, result: ProbeResult) -> None:
        status = "OK " if result.ok else "ERR"
        print(
            f"   [{status}] {result.check:<14} {result.model:<36} {result.location:<12} "
            f"{result.error or result.transcript[:60]}"
        )
        if result.input_transcript:
            print(f"         heard:   {result.input_transcript}")
            print(f"         replied: {result.transcript}")
        self.results.append(result)

    def _live_medians(self) -> dict[tuple[str, str], int]:
        """Median time to first audio per (model, location) over the repeated connect runs.

        A single sample is noisy (home networks vary by seconds), so the median decides.
        """
        samples: dict[tuple[str, str], list[int]] = {}
        for r in self.results:
            if r.check == "connect" and r.ok and r.first_audio_ms is not None:
                samples.setdefault((r.model, r.location), []).append(r.first_audio_ms)
        return {key: int(statistics.median(values)) for key, values in samples.items()}

    def _best_live(self) -> tuple[str, str] | None:
        medians = self._live_medians()
        if not medians:
            return None
        return min(medians, key=lambda key: (LIVE_MODELS.index(key[0]), medians[key]))

    def _report(self) -> None:
        OUT_DIR.mkdir(exist_ok=True)
        out = OUT_DIR / "results.json"
        out.write_text(
            json.dumps([asdict(r) for r in self.results], indent=2, ensure_ascii=False),
            encoding="utf-8",  # Windows defaults to cp1252, which cannot hold Gujarati
        )
        print("\nSummary")
        print(
            f"{'check':<14} {'model':<36} {'location':<12} {'ok':<4} {'setup':>6} {'1st audio':>9}"
        )
        for r in self.results:
            print(
                f"{r.check:<14} {r.model:<36} {r.location:<12} {'yes' if r.ok else 'no':<4} "
                f"{r.setup_ms or '-':>6} {r.first_audio_ms or '-':>9}"
            )
        medians = self._live_medians()
        if medians:
            print("\nMedian time to first audio (connect runs)")
            for (model, location), ms in sorted(medians.items(), key=lambda item: item[1]):
                print(f"  {model:<36} {location:<12} {ms:>6} ms")
        best = self._best_live()
        if best:
            print(f"\nRecommended: LIVE_MODEL={best[0]}  GOOGLE_CLOUD_LOCATION={best[1]}")
        print(f"Listen to the replies in {OUT_DIR}/ and send me results.json.")


def main() -> None:
    parser = argparse.ArgumentParser(description="FloorVox Step 1 platform check")
    parser.add_argument("--wav", type=Path, help="16 kHz mono 16-bit WAV of your own speech")
    parser.add_argument(
        "--repeats", type=int, default=3, help="connect runs per model x location (default 3)"
    )
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # print Gujarati safely on Windows consoles
    asyncio.run(PlatformCheck(get_settings().google_cloud_project, args.wav, args.repeats).run())


if __name__ == "__main__":
    main()
