from app.models.latency import TurnLatency
from app.voice.latency import LatencyRecorder, TurnTimer, percentile


def test_percentile_nearest_rank() -> None:
    values = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]
    assert percentile(values, 50) == 500
    assert percentile(values, 95) == 1000
    assert percentile([], 50) is None


def test_recorder_summary() -> None:
    recorder = LatencyRecorder()
    for ms in (400, 600, 800):
        recorder.record(TurnLatency(ms=ms, source="vad"))
    summary = recorder.summary()
    assert (summary.count, summary.last_ms, summary.p50_ms, summary.p95_ms) == (3, 800, 600, 800)
    assert summary.sources == {"vad": 3}


def test_timer_prefers_vad_and_measures_first_chunk_only() -> None:
    timer = TurnTimer()
    timer.vad_end(10.0)
    assert timer.first_audio(10.65, energy_end_at=10.2) == TurnLatency(
        ms=650, source="vad", vad_wait_ms=0
    )
    assert timer.first_audio(10.9, energy_end_at=10.2) is None


def test_timer_falls_back_to_energy_and_skips_impossible_values() -> None:
    timer = TurnTimer()
    assert timer.first_audio(5.5, energy_end_at=5.0) == TurnLatency(ms=500, source="energy")
    timer.reset()
    timer.vad_end(6.0)
    assert timer.first_audio(5.9, energy_end_at=None) is None  # reply before speech ended


def test_timer_text_turn() -> None:
    timer = TurnTimer()
    timer.text_sent(1.0)
    assert timer.first_audio(1.8, energy_end_at=0.5) == TurnLatency(ms=800, source="text")


def test_energy_fallback_ignores_stale_marker() -> None:
    timer = TurnTimer()
    assert timer.first_audio(9.0, energy_end_at=3.0) is None


def test_vad_turn_measured_from_last_speech_before_decision() -> None:
    timer = TurnTimer()
    timer.vad_end(decided_at=7.0, speech_end_at=6.35)  # Gemini decided 650 ms after speech
    assert timer.first_audio(7.06, energy_end_at=6.35) == TurnLatency(
        ms=710, source="vad", vad_wait_ms=650
    )
