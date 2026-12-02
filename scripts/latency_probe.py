"""Measures end-of-speech to first-audio latency through the real FloorVox voice endpoint.

Streams a recording into /ws/voice in real time, exactly like a phone (40 ms frames, then
silence, as an open mic sends), and times every reply against the speech in the recording:

- first reply: from the end of the speech just before it. If the supervisor paused mid-report,
  the model may answer that pause; the run is then marked "split".
- full reply: the first reply that starts after the supervisor's last word, measured from that
  word. This is the wait after a complete report, the number to report as latency.

    uv run python -m scripts.latency_probe --url wss://<service-host>/ws/voice \
        --wav audio-samples/my_hinglish.wav --runs 10

Results are printed and saved to eval/results/latency-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import wave
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import websockets

from app.voice.audio import BYTES_PER_SAMPLE, IN_RATE, speech_segments
from app.voice.latency import percentile

FRAME_MS = 40
FRAME_BYTES = IN_RATE * FRAME_MS // 1000 * BYTES_PER_SAMPLE
REPLY_TIMEOUT_S = 10.0
RESULTS_DIR = Path(__file__).resolve().parents[1] / "eval" / "results"


@dataclass
class ProbeRun:
    run: int
    full_reply_ms: int | None = None  # last word of the recording -> first byte of the reply
    first_reply_ms: int | None = None  # nearest earlier speech end -> first reply byte
    split: bool = False  # the model answered a mid-report pause before the report ended
    interruptions: int = 0
    server_ms: list[int] = field(default_factory=list)
    vad_wait_ms: list[int] = field(default_factory=list)
    heard: str = ""
    said: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class ProbeReport:
    url: str
    wav: str
    speech_segments: list[tuple[float, float]]
    runs: list[ProbeRun] = field(default_factory=list)

    def stats(self, values: list[int]) -> dict:
        return {
            "count": len(values),
            "p50_ms": percentile(values, 50),
            "p95_ms": percentile(values, 95),
        }

    def summary(self) -> dict:
        return {
            "full_reply": self.stats([r.full_reply_ms for r in self.runs if r.full_reply_ms]),
            "first_reply": self.stats([r.first_reply_ms for r in self.runs if r.first_reply_ms]),
            "server": self.stats([ms for r in self.runs for ms in r.server_ms]),
            "vad_wait": self.stats([ms for r in self.runs for ms in r.vad_wait_ms]),
            "split_runs": sum(r.split for r in self.runs),
        }


class Recording:
    """A 16 kHz mono PCM16 WAV and the stretches of speech in it."""

    def __init__(self, path: Path) -> None:
        with wave.open(str(path), "rb") as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (IN_RATE, 1, 2):
                raise SystemExit(f"{path} must be 16 kHz mono 16-bit WAV")
            self.pcm = w.readframes(w.getnframes())
        self.segments = speech_segments(self.pcm)
        if not self.segments:
            raise SystemExit(f"No speech found in {path}")

    @property
    def last_word_s(self) -> float:
        return self.segments[-1][1]

    def speech_end_before(self, stream_s: float) -> float | None:
        ends = [end for _, end in self.segments if end <= stream_s]
        return ends[-1] if ends else None

    def frames(self):
        for i in range(0, len(self.pcm), FRAME_BYTES):
            yield self.pcm[i : i + FRAME_BYTES]


class TranscriptBuffer:
    """Joins streamed transcript pieces; a final message may repeat the whole sentence."""

    def __init__(self) -> None:
        self.text = ""

    def add(self, piece: str, final: bool) -> None:
        self.text = piece if final and len(piece) >= len(self.text) else self.text + piece


class LatencyProbe:
    def __init__(self, url: str, recording: Recording) -> None:
        self._url = url
        self._recording = recording

    async def run_once(self, number: int) -> ProbeRun:
        result = ProbeRun(run=number)
        try:
            async with websockets.connect(self._url, max_size=None) as ws:
                ready = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if ready.get("type") != "ready":
                    raise RuntimeError(f"unexpected first message: {ready}")
                start = time.perf_counter()
                done = asyncio.Event()
                sender = asyncio.create_task(self._send(ws, start, done))
                await self._receive(ws, start, result, done)
                sender.cancel()
        except Exception as exc:  # noqa: BLE001 - recorded per run
            result.error = result.error or f"{type(exc).__name__}: {exc}"[:200]
        return result

    async def _send(self, ws, start: float, done: asyncio.Event) -> None:
        """Streams the recording, then silence like an open mic, until the reply completes."""
        sent = 0
        for frame in self._recording.frames():
            await self._pace(start, sent)
            await ws.send(frame)
            sent += 1
        silence = b"\x00" * FRAME_BYTES
        while not done.is_set():
            await self._pace(start, sent)
            await ws.send(silence)
            sent += 1

    @staticmethod
    async def _pace(start: float, frames_sent: int) -> None:
        # Frame n is due once n frames of audio have "happened", as from a real microphone.
        due = start + frames_sent * FRAME_MS / 1000
        await asyncio.sleep(max(0.0, due - time.perf_counter()))

    async def _receive(self, ws, start: float, result: ProbeRun, done: asyncio.Event) -> None:
        rec = self._recording
        deadline = start + rec.last_word_s + REPLY_TIMEOUT_S
        heard, said = TranscriptBuffer(), TranscriptBuffer()
        reply_started = False
        while True:
            timeout = deadline - time.perf_counter()
            if timeout <= 0:
                result.error = result.error or "no complete reply after the report"
                break
            try:
                message = await asyncio.wait_for(ws.recv(), timeout)
            except TimeoutError:
                continue
            now_s = time.perf_counter() - start
            if isinstance(message, bytes):
                if not reply_started:
                    reply_started = self._on_reply_start(result, now_s)
                continue
            event = json.loads(message)
            kind = event.get("type")
            if kind == "heard":
                heard.add(event["text"], event.get("final", False))
            elif kind == "said":
                said.add(event["text"], event.get("final", False))
            elif kind == "latency":
                result.server_ms.append(event["ms"])
                if event.get("vad_wait_ms") is not None:
                    result.vad_wait_ms.append(event["vad_wait_ms"])
            elif kind in ("interrupted", "turn_complete"):
                result.interruptions += kind == "interrupted"
                if said.text:
                    result.said.append(said.text)
                said, reply_started = TranscriptBuffer(), False
                if kind == "turn_complete" and result.full_reply_ms is not None:
                    break  # the reply to the complete report has finished
            elif kind in ("error", "session_end"):
                result.error = event.get("message", kind)
                break
        result.heard = heard.text
        done.set()

    def _on_reply_start(self, result: ProbeRun, now_s: float) -> bool:
        rec = self._recording
        speech_end = rec.speech_end_before(now_s)
        if result.first_reply_ms is None and speech_end is not None:
            result.first_reply_ms = int((now_s - speech_end) * 1000)
        if now_s < rec.last_word_s:
            result.split = True  # answered a pause; the supervisor was still reporting
        elif result.full_reply_ms is None:
            result.full_reply_ms = int((now_s - rec.last_word_s) * 1000)
        return True


def fmt(ms: int | None) -> str:
    return "-" if ms is None else f"{ms}"


async def main_async(args: argparse.Namespace) -> None:
    recording = Recording(args.wav)
    report = ProbeReport(url=args.url, wav=str(args.wav), speech_segments=recording.segments)
    probe = LatencyProbe(args.url, recording)
    pauses = ", ".join(f"{a:.2f}-{b:.2f}s" for a, b in recording.segments)
    print(f"Speech in {args.wav}: {pauses}. Last word at {recording.last_word_s:.2f}s.")
    print(f"{args.runs} runs:")
    for n in range(1, args.runs + 1):
        run = await probe.run_once(n)
        report.runs.append(run)
        print(
            f"  run {n:>2}: full reply {fmt(run.full_reply_ms):>5} ms | first reply "
            f"{fmt(run.first_reply_ms):>5} ms{' (split)' if run.split else ''} | server "
            f"{run.server_ms} ms, Gemini waited {run.vad_wait_ms} ms {run.error}"
        )
        if n == 1:
            print(f"          heard:   {run.heard}")
            for reply in run.said:
                print(f"          replied: {reply}")
    summary = report.summary()
    print()
    labels = {
        "full_reply": "After full report (device)",
        "first_reply": "First reply (device)",
        "server": "Server-measured turns",
        "vad_wait": "Gemini end-of-turn wait",
    }
    for key, label in labels.items():
        s = summary[key]
        p50, p95 = fmt(s["p50_ms"]), fmt(s["p95_ms"])
        print(f"{label:<28} p50 {p50:>5} ms, p95 {p95:>5} ms (n={s['count']})")
    print(f"Runs where FloorVox answered a mid-report pause: {summary['split_runs']}/{args.runs}")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"latency-{datetime.now():%Y%m%d-%H%M%S}.json"
    payload = {**asdict(report), "summary": summary}
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description="FloorVox end-of-speech to first-audio probe")
    parser.add_argument("--url", default="ws://localhost:8080/ws/voice")
    parser.add_argument("--wav", type=Path, required=True, help="16 kHz mono 16-bit WAV")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
