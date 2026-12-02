"""Audio helpers for the voice path: PCM formats, loudness, and timing of the user's speech.

Browser and Gemini both use raw little-endian 16-bit mono PCM: 16 kHz in, 24 kHz out.
"""

from __future__ import annotations

import math
import sys
from array import array
from bisect import bisect_right
from collections import deque

IN_RATE = 16_000
OUT_RATE = 24_000
BYTES_PER_SAMPLE = 2
IN_MIME = f"audio/pcm;rate={IN_RATE}"


def pcm16_samples(chunk: bytes) -> array:
    samples = array("h")
    samples.frombytes(chunk[: len(chunk) - len(chunk) % BYTES_PER_SAMPLE])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def pcm16_rms(chunk: bytes) -> float:
    """Root-mean-square level of a PCM16 chunk (0 to 32767)."""
    samples = pcm16_samples(chunk)
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def speech_end_offset(
    pcm: bytes, rate: int = IN_RATE, window_ms: int = 50, relative_threshold: float = 0.1
) -> float | None:
    """Seconds from the start of a clean recording to the end of the last speech.

    A window counts as speech when its level is above `relative_threshold` of the loudest
    window. Meant for clean recordings (latency probe); live audio uses the server's VAD.
    """
    window_bytes = rate * window_ms // 1000 * BYTES_PER_SAMPLE
    levels = [pcm16_rms(pcm[i : i + window_bytes]) for i in range(0, len(pcm), window_bytes)]
    if not levels or max(levels) == 0:
        return None
    threshold = max(levels) * relative_threshold
    last = max(i for i, level in enumerate(levels) if level >= threshold)
    return (last + 1) * window_ms / 1000


def speech_segments(
    pcm: bytes,
    rate: int = IN_RATE,
    window_ms: int = 50,
    relative_threshold: float = 0.1,
    min_gap_ms: int = 150,
) -> list[tuple[float, float]]:
    """(start, end) seconds of each stretch of speech in a clean recording.

    Gaps shorter than `min_gap_ms` (between words) are merged; longer ones are real pauses,
    where a live model may decide the turn is over.
    """
    window_bytes = rate * window_ms // 1000 * BYTES_PER_SAMPLE
    levels = [pcm16_rms(pcm[i : i + window_bytes]) for i in range(0, len(pcm), window_bytes)]
    if not levels or max(levels) == 0:
        return []
    threshold = max(levels) * relative_threshold
    segments: list[list[int]] = []
    for i, level in enumerate(levels):
        if level < threshold:
            continue
        if segments and (i - segments[-1][1]) * window_ms < min_gap_ms:
            segments[-1][1] = i + 1
        else:
            segments.append([i, i + 1])
    step = window_ms / 1000
    return [(round(a * step, 3), round(b * step, 3)) for a, b in segments]


def parse_duration(value: str | None) -> float | None:
    """Parses a protobuf duration string such as '3.240s' into seconds."""
    if not value:
        return None
    try:
        return float(value.rstrip("s"))
    except ValueError:
        return None


class AudioClock:
    """Maps a position in the uploaded audio stream to the wall-clock time it arrived.

    Gemini reports voice activity as an offset into the audio stream. Recording when each
    chunk arrived lets that offset be turned into a moment in time, so latency can be
    measured from the real end of speech rather than from when the server decided it ended.
    """

    def __init__(self, rate: int = IN_RATE) -> None:
        self._rate = rate
        self._ends: list[float] = []  # stream seconds at the end of each chunk
        self._arrivals: list[float] = []  # wall time each chunk arrived
        self._total_seconds = 0.0

    def add(self, nbytes: int, arrived_at: float) -> None:
        self._total_seconds += nbytes / BYTES_PER_SAMPLE / self._rate
        self._ends.append(self._total_seconds)
        self._arrivals.append(arrived_at)

    def time_at(self, offset_seconds: float) -> float | None:
        if not self._ends or offset_seconds > self._ends[-1]:
            return None
        index = min(bisect_right(self._ends, offset_seconds), len(self._ends) - 1)
        chunk_end = self._ends[index]
        # The chunk arrived whole; the moment inside it is earlier by the audio still to come.
        return self._arrivals[index] - (chunk_end - offset_seconds)


class EnergyEndTracker:
    """Fallback end-of-speech marker: the last chunk clearly louder than the background.

    A chunk counts as speech when it is above both the background (a running noise floor, so a
    steady machine hum does not count) and a tenth of the recent speech peak (so the quiet end of
    a soft voice still counts). A fixed level would cut quiet speakers off early.
    """

    def __init__(
        self, minimum_rms: float = 60.0, ratio: float = 3.0, relative_to_peak: float = 0.1
    ) -> None:
        self._minimum = minimum_rms
        self._ratio = ratio
        self._relative = relative_to_peak
        self._noise_floor = 0.0
        self._peak = 0.0
        self.last_voice_at: float | None = None
        self._voiced_at: deque[float] = deque(maxlen=500)  # ~20 s of 40 ms chunks

    @property
    def threshold(self) -> float:
        return max(self._minimum, self._noise_floor * self._ratio, self._peak * self._relative)

    def feed(self, chunk: bytes, arrived_at: float) -> bool:
        level = pcm16_rms(chunk)
        voiced = level >= self.threshold
        # Peak follows loud speech at once and fades over ~10 s, adapting to each speaker.
        self._peak = max(level, self._peak * 0.996)
        if voiced:
            self.last_voice_at = arrived_at
            self._voiced_at.append(arrived_at)
        # Noise floor falls fast and rises slowly: steady machine noise lifts it within a few
        # seconds, while short bursts of speech barely move it.
        if level < self._noise_floor:
            self._noise_floor = level
        else:
            self._noise_floor += 0.005 * (level - self._noise_floor)
        return voiced

    def last_voice_before(self, moment: float, within: float = 3.0) -> float | None:
        """Last loud chunk at or before `moment` (and no more than `within` seconds earlier)."""
        for at in reversed(self._voiced_at):
            if at <= moment:
                return at if moment - at <= within else None
        return None
