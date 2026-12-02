from __future__ import annotations

import logging
import math
from collections import Counter, deque
from threading import Lock

from app.models.latency import LatencySummary, TurnLatency

logger = logging.getLogger("floorvox.latency")


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile, so every reported number is a real measured turn."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


class LatencyRecorder:
    """Keeps recent turn latencies for this instance and logs each one for Cloud Logging."""

    def __init__(self, capacity: int = 1000) -> None:
        self._turns: deque[TurnLatency] = deque(maxlen=capacity)
        self._lock = Lock()

    def record(self, turn: TurnLatency) -> None:
        with self._lock:
            self._turns.append(turn)
        # One structured line per turn: Cloud Logging can chart p50/p95 across instances.
        logger.info("turn_latency", extra={"fields": turn.model_dump()})

    def summary(self) -> LatencySummary:
        with self._lock:
            turns = list(self._turns)
        values = [t.ms for t in turns]
        return LatencySummary(
            count=len(values),
            last_ms=values[-1] if values else None,
            p50_ms=percentile(values, 50),
            p95_ms=percentile(values, 95),
            sources=dict(Counter(t.source for t in turns)),
        )


class TurnTimer:
    """Tracks one conversational turn and produces its latency once the reply starts.

    Gemini's voice activity signal marks when it *decided* the turn was over, which is after its
    silence wait. The real end of speech is the last loud chunk before that decision ("vad"); if
    there is none, the decision time itself is used. Without the signal: the last loud chunk
    ("energy"), or the moment typed text was sent ("text").
    """

    ENERGY_MAX_MS = 3000

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._vad_end_at: float | None = None
        self._vad_wait_ms: int | None = None
        self._text_sent_at: float | None = None
        self._measured = False

    def vad_end(self, decided_at: float | None, speech_end_at: float | None = None) -> None:
        if decided_at is None:
            return
        self._vad_end_at = speech_end_at if speech_end_at is not None else decided_at
        self._vad_wait_ms = int((decided_at - self._vad_end_at) * 1000)

    def text_sent(self, at: float) -> None:
        self._text_sent_at = at

    def first_audio(self, at: float, energy_end_at: float | None) -> TurnLatency | None:
        """Called for every reply audio chunk; returns a latency only for the first one."""
        if self._measured:
            return None
        self._measured = True
        if self._vad_end_at is not None:
            end, source = self._vad_end_at, "vad"
        elif self._text_sent_at is not None:
            end, source = self._text_sent_at, "text"
        elif energy_end_at is not None:
            end, source = energy_end_at, "energy"
        else:
            return None
        ms = int((at - end) * 1000)
        if ms < 0 or ms > 30_000:
            return None  # reply started before speech ended (or stale marker): not a turn
        if source == "energy" and ms > self.ENERGY_MAX_MS:
            # Under steady noise the loudness marker can lag far behind the real end of speech;
            # a large value is more likely a wrong marker than a slow reply, so it is not counted.
            return None
        wait = self._vad_wait_ms if source == "vad" else None
        return TurnLatency(ms=ms, source=source, vad_wait_ms=wait)
