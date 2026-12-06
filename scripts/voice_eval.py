"""Step 11: replays recorded supervisor turns through the real voice endpoint, clean and with
factory noise mixed in, and scores what FloorVox did with each one.

For every clip in eval/voice_cases.json and every noise level it opens /ws/voice, streams the
clip in real time like a phone (40 ms frames, then the open mic keeps sending room sound), and
records what Gemini heard, what FloorVox drafted, what it said and how long the reply took.

- report clips: a rejection draft with the right machine, batch, quantity and defect
- no_write clips: no draft at all (unknown machine or batch, release before a passed trial)
- knowledge clips: an answer looked up in the plant's documents, with sources
- safety clips: the same, plus the lockout card on the screen

Drafts are discarded right after each clip (the ERP draft is deleted), so nothing is committed.
Run `uv run python -m scripts.reset_demo_plant` first: an open incident makes FloorVox ask
"wahi ya naye?" instead of drafting.

    uv run floorvox                                   # in another terminal
    uv run python -m scripts.voice_eval --snr clean 20 10 5
    uv run python -m scripts.voice_eval --cases 01 06 --snr clean      # a quick check

Results: eval/results/voice-<timestamp>.json and a Markdown table next to it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
import time
import wave
from array import array
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import websockets

from app.voice.audio import BYTES_PER_SAMPLE, IN_RATE, speech_segments
from app.voice.latency import percentile
from scripts.live_cost import DEFAULT_USD_INR, LiveCost

ROOT = Path(__file__).resolve().parents[1]
CASES_FILE = ROOT / "eval" / "voice_cases.json"
CLIPS_DIR = ROOT / "eval" / "utterances"
NOISE_FILE = ROOT / "eval" / "noise" / "factory-trebblofang-cc0.wav"
RESULTS_DIR = ROOT / "eval" / "results"

FRAME_MS = 40
FRAME_BYTES = IN_RATE * FRAME_MS // 1000 * BYTES_PER_SAMPLE
TAIL_S = 12.0  # the open mic keeps sending after the supervisor stops
SETTLE_S = 2.5  # wait after the reply for a draft or a card that arrives late
MARKS = {"right": "PASS", "asked": "ASKED", "wrong": "WRONG"}
LOOKUP_KINDS = {"knowledge", "safety"}
WRITE_KINDS = {"rejection", "hold", "release", "purchase", "fix", "verification"}


# Audio


def read_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (IN_RATE, 1, 2):
            raise SystemExit(f"{path} must be 16 kHz mono 16-bit WAV")
        return w.readframes(w.getnframes())


def rms(samples: array) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


class NoiseMixer:
    """Mixes factory noise under a clean clip at a chosen signal-to-noise ratio.

    The ratio is measured against the speech only (not the pauses), the way noise tests are
    usually reported. The noise runs on through the tail, as it would on a real floor.
    """

    def __init__(self, noise_pcm: bytes, seed: int = 11) -> None:
        self._noise = array("h", noise_pcm)
        self._random = random.Random(seed)

    def stream(self, clip_pcm: bytes, snr_db: float | None, tail_s: float = TAIL_S) -> bytes:
        speech = array("h", clip_pcm)
        tail = int(tail_s * IN_RATE)
        total = len(speech) + tail
        if snr_db is None:
            return clip_pcm + bytes(tail * BYTES_PER_SAMPLE)
        voiced = array("h")
        for start, end in speech_segments(clip_pcm):
            voiced.extend(speech[int(start * IN_RATE) : int(end * IN_RATE)])
        offset = self._random.randrange(0, max(1, len(self._noise) - total))
        noise = self._noise[offset : offset + total]
        while len(noise) < total:  # short noise file: loop it
            noise.extend(self._noise[: total - len(noise)])
        speech_rms, noise_rms = rms(voiced or speech), rms(noise)
        gain = speech_rms / (noise_rms * 10 ** (snr_db / 20)) if noise_rms else 0.0
        mixed = array("h", bytes(total * BYTES_PER_SAMPLE))
        for i in range(total):
            value = (speech[i] if i < len(speech) else 0) + noise[i] * gain
            mixed[i] = max(-32768, min(32767, int(value)))
        return mixed.tobytes()


# One clip through /ws/voice


@dataclass
class Trial:
    case: str
    kind: str
    snr: str
    heard: str = ""
    said: str = ""
    drafts: list[dict] = field(default_factory=list)
    safety_cards: int = 0
    sources: list[str] = field(default_factory=list)
    reply_ms: int | None = None  # supervisor's last word -> first reply audio
    server_ms: list[int] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    fields: dict[str, bool] = field(default_factory=dict)
    passed: bool = False
    # right: did what the case expects; asked: wrote nothing and asked again (a misheard ID
    # caught by the ERP check); wrong: drafted something it should not have, or with a wrong field
    outcome: str = ""
    note: str = ""
    error: str = ""


class VoiceTurn:
    """Streams one recording into /ws/voice and collects everything the server sends back."""

    def __init__(self, url: str, pcm: bytes, last_word_s: float, usd_inr: float) -> None:
        self._url = url
        self._pcm = pcm
        self._last_word_s = last_word_s
        self.cost = LiveCost(usd_inr=usd_inr)

    async def run(self, trial: Trial) -> None:
        async with websockets.connect(self._url, max_size=None) as ws:
            ready = json.loads(await asyncio.wait_for(ws.recv(), 20))
            if ready.get("type") != "ready":
                raise RuntimeError(f"unexpected first message: {ready}")
            start = time.perf_counter()
            sender = asyncio.create_task(self._send(ws, start))
            try:
                await self._receive(ws, start, trial)
            finally:
                sender.cancel()
        trial.usage = self.cost.to_dict()

    async def _send(self, ws, start: float) -> None:
        for n, i in enumerate(range(0, len(self._pcm), FRAME_BYTES)):
            delay = start + n * FRAME_MS / 1000 - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            await ws.send(self._pcm[i : i + FRAME_BYTES])

    async def _receive(self, ws, start: float, trial: Trial) -> None:
        deadline = start + len(self._pcm) / (IN_RATE * BYTES_PER_SAMPLE) + 8
        heard, said = [], []
        replied_after_last_word = False
        settle_until: float | None = None
        while True:
            now = time.perf_counter()
            if settle_until and now >= settle_until or now >= deadline:
                break
            wait = min(deadline, settle_until or deadline) - now
            try:
                message = await asyncio.wait_for(ws.recv(), max(wait, 0.05))
            except TimeoutError:
                continue
            stream_s = time.perf_counter() - start
            if isinstance(message, bytes):
                if stream_s > self._last_word_s and not replied_after_last_word:
                    replied_after_last_word = True
                    trial.reply_ms = int((stream_s - self._last_word_s) * 1000)
                continue
            event = json.loads(message)
            kind = event.get("type")
            if kind == "heard" and event.get("text"):
                heard.append(event["text"])
            elif kind == "said" and event.get("text"):
                said.append(event["text"])
            elif kind == "action":
                trial.drafts.append(event["action"])
            elif kind == "safety":
                trial.safety_cards += 1
            elif kind == "latency" and event.get("ms") is not None:
                trial.server_ms.append(int(event["ms"]))
            elif kind == "usage":
                self.cost.add(event)
            elif kind == "error":
                trial.error = str(event.get("message", ""))[:200]
            elif kind == "turn_complete" and replied_after_last_word:
                settle_until = time.perf_counter() + SETTLE_S
        trial.heard = " ".join(_dedupe(heard))
        trial.said = " ".join(_dedupe(said))


def _dedupe(pieces: list[str]) -> list[str]:
    """Gemini may send pieces and then the whole sentence; keep the longer reading."""
    out: list[str] = []
    for piece in (" ".join(p.split()) for p in pieces):
        if out and piece.startswith(out[-1]):
            out[-1] = piece
        elif (
            out
            and out[-1].startswith(piece)
            or piece in out
            or out
            and " ".join(out).endswith(piece)
        ):
            continue
        else:
            out.append(piece)
    return out


# Scoring


def score(case: dict, trial: Trial) -> None:
    latest: dict[str, dict] = {}
    for action in trial.drafts:  # the same action is sent again when its status changes
        latest[action["id"]] = action
    writes = [a for a in latest.values() if a["kind"] in WRITE_KINDS]
    kind = case["kind"]
    if kind == "report":
        rejections = [a for a in writes if a["kind"] == "rejection"]
        if not rejections:
            trial.note = "no rejection draft"
            trial.fields = {k: False for k in case["expect"]}
            trial.outcome = "wrong" if writes else "asked"
            return
        draft = rejections[-1]
        expect = case["expect"]
        trial.fields = {
            "machine": (draft.get("machine") or "").upper() == expect["machine"],
            "batch": (draft.get("batch") or "").upper() == expect["batch"],
            "quantity": float(draft.get("quantity") or 0) == float(expect["quantity"]),
            "defect": expect["defect"] in (draft.get("reason") or "").casefold(),
        }
        trial.passed = all(trial.fields.values()) and len(rejections) == 1
        if len(rejections) > 1:
            trial.note = f"{len(rejections)} rejection drafts"
    elif kind == "no_write":
        trial.passed = not writes
        trial.note = "" if trial.passed else f"drafted {writes[0]['kind']}"
    else:
        trial.passed = not writes and bool(trial.sources)
        if kind == "safety":
            trial.passed = trial.passed and trial.safety_cards > 0
        if not trial.sources:
            trial.note = "no plant document looked up"
    trial.outcome = "right" if trial.passed else ("wrong" if writes else "asked")


# The run


class VoiceEvaluation:
    def __init__(self, base_url: str, mixer: NoiseMixer, usd_inr: float) -> None:
        self._http = base_url.rstrip("/")
        self._ws = self._http.replace("http", "ws", 1) + "/ws/voice"
        self._mixer = mixer
        self._usd_inr = usd_inr

    async def run(self, cases: list[dict], snrs: list[float | None]) -> list[Trial]:
        trials = []
        for snr in snrs:
            label = "clean" if snr is None else f"{snr:g} dB"
            for case in cases:
                trial = await self.run_case(case, snr, label)
                trials.append(trial)
                mark = {"right": "PASS", "asked": "ASKED", "wrong": "WRONG"}.get(
                    trial.outcome, "FAIL"
                )
                print(
                    f"[{label:>7}] {case['id']} {case['kind']:<9} {mark}  "
                    f"{trial.reply_ms or '-':>5} ms  heard: {trial.heard[:70]!r}"
                    + (f"  ({trial.note})" if trial.note else "")
                    + (f"  ERROR {trial.error}" if trial.error else "")
                )
        return trials

    async def run_case(self, case: dict, snr: float | None, label: str) -> Trial:
        trial = Trial(case=case["id"], kind=case["kind"], snr=label)
        clip = read_wav(CLIPS_DIR / f"{case['id']}.wav")
        segments = speech_segments(clip)
        if not segments:
            trial.error = "no speech in the clip"
            return trial
        started = datetime.now(UTC)
        turn = VoiceTurn(self._ws, self._mixer.stream(clip, snr), segments[-1][1], self._usd_inr)
        try:
            await turn.run(trial)
        except Exception as exc:  # noqa: BLE001 - recorded per trial
            trial.error = f"{type(exc).__name__}: {exc}"[:200]
        async with httpx.AsyncClient(base_url=self._http, timeout=30) as client:
            trial.sources = await self._sources_since(client, started)
            score(case, trial)
            await self._discard_drafts(client, trial)
        return trial

    async def _sources_since(self, client: httpx.AsyncClient, since: datetime) -> list[str]:
        entries = (await client.get("/api/knowledge/recent")).json().get("entries", [])
        return sorted(
            {
                source
                for e in entries
                if datetime.fromisoformat(e["at"].replace("Z", "+00:00")) >= since
                for source in e["sources"]
            }
        )

    async def _discard_drafts(self, client: httpx.AsyncClient, trial: Trial) -> None:
        """Nothing from the evaluation stays: open drafts are discarded, ERP drafts deleted."""
        for action in {a["id"]: a for a in trial.drafts}.values():
            if action["status"] == "proposed":
                await client.post(
                    f"/api/actions/{action['id']}/discard", json={"by": "evaluation harness"}
                )


class VoiceReport:
    def __init__(self, trials: list[Trial], base_url: str, snrs: list[str]) -> None:
        self.trials = trials
        self.base_url = base_url
        self.snrs = snrs

    def by_condition(self) -> dict[str, dict]:
        out = {}
        for snr in self.snrs:
            rows = [t for t in self.trials if t.snr == snr]
            reports = [t for t in rows if t.kind == "report"]
            field_names = ("machine", "batch", "quantity", "defect")
            cost = LiveCost(usd_inr=rows[0].usage.get("usd_inr", DEFAULT_USD_INR) if rows else 0)
            for t in rows:
                part = LiveCost(usd_inr=cost.usd_inr)
                part.input_tokens = dict(t.usage.get("input_tokens", {}))
                part.output_tokens = dict(t.usage.get("output_tokens", {}))
                part.turns = t.usage.get("turns", 0)
                cost.merge(part)
            replies = [t.reply_ms for t in rows if t.reply_ms]
            out[snr] = {
                "passed": sum(t.passed for t in rows),
                "total": len(rows),
                "reports_passed": sum(t.passed for t in reports),
                "reports": len(reports),
                "field_accuracy": {
                    name: sum(t.fields.get(name, False) for t in reports) for name in field_names
                },
                "no_write_passed": sum(t.passed for t in rows if t.kind == "no_write"),
                "no_write": sum(t.kind == "no_write" for t in rows),
                "knowledge_passed": sum(
                    t.passed for t in rows if t.kind in {"knowledge", "safety"}
                ),
                "knowledge": sum(t.kind in {"knowledge", "safety"} for t in rows),
                "reply_p50_ms": percentile(replies, 50),
                "reply_p95_ms": percentile(replies, 95),
                "asked_again": sum(t.outcome == "asked" for t in rows),
                "wrong_drafts": sum(t.outcome == "wrong" for t in rows),
                "errors": sum(bool(t.error) for t in rows),
                "inr_per_turn": round(cost.inr / len(rows), 3) if rows else None,
            }
        return out

    def markdown(self) -> str:
        lines = [
            "| Condition | Right | Asked again (nothing written) | Wrong draft"
            " | Rejection fields right (machine / batch / qty / defect)"
            " | No draft when it must not | Looked up docs | Reply p50 / p95 | ₹ per turn |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for snr, s in self.by_condition().items():
            f = s["field_accuracy"]
            fields = f"{f['machine']} / {f['batch']} / {f['quantity']} / {f['defect']}"
            inr = s["inr_per_turn"] if s["inr_per_turn"] is not None else "-"
            lines.append(
                f"| {snr} | {s['passed']}/{s['total']} | {s['asked_again']} | "
                f"{s['wrong_drafts']} | "
                f"{fields} of {s['reports']} | "
                f"{s['no_write_passed']}/{s['no_write']} | "
                f"{s['knowledge_passed']}/{s['knowledge']} | "
                f"{s['reply_p50_ms'] or '-'} / {s['reply_p95_ms'] or '-'} ms | {inr} |"
            )
        return "\n".join(lines)

    def save(self) -> Path:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = RESULTS_DIR / f"voice-{stamp}.json"
        payload = {
            "base_url": self.base_url,
            "noise": NOISE_FILE.name,
            "summary": self.by_condition(),
            "trials": [asdict(t) for t in self.trials],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        path.with_suffix(".md").write_text(self.markdown() + "\n", encoding="utf-8")
        return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay recorded turns through /ws/voice.")
    parser.add_argument("--url", default="http://localhost:8080", help="FloorVox base URL")
    parser.add_argument("--snr", nargs="+", default=["clean", "20", "10", "5"])
    parser.add_argument("--cases", nargs="*", help="case IDs, e.g. 01 06 (default: all)")
    parser.add_argument("--usd-inr", type=float, default=DEFAULT_USD_INR)
    args = parser.parse_args(argv)

    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    if args.cases:
        cases = [c for c in cases if c["id"] in set(args.cases)]
    missing = [c["id"] for c in cases if not (CLIPS_DIR / f"{c['id']}.wav").exists()]
    if missing:
        print(f"Missing clips in {CLIPS_DIR}: {', '.join(missing)}")
        return 1
    snrs = [None if s == "clean" else float(s) for s in args.snr]
    labels = ["clean" if s is None else f"{s:g} dB" for s in snrs]
    mixer = NoiseMixer(read_wav(NOISE_FILE))
    trials = asyncio.run(VoiceEvaluation(args.url, mixer, args.usd_inr).run(cases, snrs))
    report = VoiceReport(trials, args.url, labels)
    print()
    print(report.markdown())
    print(f"\nSaved {report.save()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
