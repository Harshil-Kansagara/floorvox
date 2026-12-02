import math
import struct

import pytest

from app.voice.audio import (
    IN_RATE,
    AudioClock,
    EnergyEndTracker,
    parse_duration,
    pcm16_rms,
    speech_end_offset,
    speech_segments,
)


def tone(seconds: float, amplitude: int, rate: int = IN_RATE) -> bytes:
    n = int(seconds * rate)
    return struct.pack(
        f"<{n}h", *(int(amplitude * math.sin(2 * math.pi * 220 * i / rate)) for i in range(n))
    )


def silence(seconds: float, rate: int = IN_RATE) -> bytes:
    return b"\x00\x00" * int(seconds * rate)


def test_rms_of_silence_and_tone() -> None:
    assert pcm16_rms(silence(0.1)) == 0
    assert pcm16_rms(tone(0.1, 10_000)) == pytest.approx(10_000 / math.sqrt(2), rel=0.02)


def test_speech_end_offset_ignores_trailing_silence() -> None:
    recording = silence(0.5) + tone(2.0, 5_000) + silence(1.2)
    assert speech_end_offset(recording) == pytest.approx(2.5, abs=0.06)


def test_parse_duration() -> None:
    assert parse_duration("3.240s") == pytest.approx(3.24)
    assert parse_duration(None) is None
    assert parse_duration("bad") is None


def test_audio_clock_maps_stream_offset_to_arrival_time() -> None:
    clock = AudioClock()
    chunk = 640 * 2  # 40 ms of 16 kHz PCM16
    for i in range(10):
        clock.add(chunk, arrived_at=100.0 + 0.04 * (i + 1))  # each chunk arrives as it ends
    # 0.2 s into the stream is the end of chunk 5, which arrived at 100.2
    assert clock.time_at(0.2) == pytest.approx(100.2)
    assert clock.time_at(0.19) == pytest.approx(100.19)
    assert clock.time_at(5.0) is None


def test_energy_tracker_learns_machine_noise() -> None:
    tracker = EnergyEndTracker()
    noise = tone(0.04, 1_500)  # steady loud hum
    for i in range(750):
        tracker.feed(noise, arrived_at=i * 0.04)
    hum_was_voiced_at = tracker.last_voice_at
    assert not tracker.feed(noise, arrived_at=30.0)  # hum no longer counts as speech
    assert tracker.feed(tone(0.04, 12_000), arrived_at=30.04)  # speech over the hum does
    assert tracker.last_voice_at == 30.04
    assert hum_was_voiced_at is not None and hum_was_voiced_at < 29.0


def test_last_voice_before_a_moment() -> None:
    tracker = EnergyEndTracker()
    loud, quiet = tone(0.04, 12_000), silence(0.04)
    for i, chunk in enumerate([loud] * 5 + [quiet] * 10 + [loud] * 5):
        tracker.feed(chunk, arrived_at=round(0.04 * (i + 1), 2))
    assert tracker.last_voice_before(0.5) == 0.2  # end of the first burst
    assert tracker.last_voice_before(0.8) == 0.8
    assert tracker.last_voice_before(10.0) is None  # nothing within 3 s


def test_speech_segments_split_on_real_pauses_only() -> None:
    word_gap = silence(0.1)
    recording = silence(0.5) + tone(1.0, 5_000) + word_gap + tone(0.5, 5_000) + silence(0.75)
    recording += tone(1.0, 5_000) + silence(1.0)
    segments = speech_segments(recording)
    assert len(segments) == 2
    assert segments[0] == pytest.approx((0.5, 2.1), abs=0.06)
    assert segments[1] == pytest.approx((2.85, 3.85), abs=0.06)


def test_quiet_speaker_tail_still_counts_as_speech() -> None:
    tracker = EnergyEndTracker()
    tracker.feed(tone(0.04, 800), arrived_at=1.0)  # a soft voice, peak level ~570
    assert tracker.feed(tone(0.04, 120), arrived_at=1.04)  # its quiet last syllable
    assert not tracker.feed(silence(0.04), arrived_at=1.08)
    assert tracker.last_voice_at == 1.04
