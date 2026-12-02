# ADR 0005: Measure latency from the end of speech, on both ends

- Status: Accepted (1 Dec 2026)

## Context
The evaluation panel asked FloorVox to demonstrate sub-second latency under real machine noise.
Step 1 showed that "time to first audio" depends on where the clock starts: measured from the end of
a recording, trailing silence hid the real wait, giving readings as low as 2 ms. Most of the real
wait is the model deciding the supervisor has finished speaking.

## Decision
Latency is **end of the supervisor's speech → first audio of the reply**, measured in two places:

1. **Server** (`TurnTimer`, every turn): the end of speech comes from Gemini's voice activity signal,
   whose stream offset is mapped to the time that audio arrived (`AudioClock`). Fallbacks: the time
   typed text was sent, or the last loud audio chunk. The source is recorded with each value.
2. **Client** (`scripts/latency_probe.py` and the phone screen): from the end of speech in the audio
   the client sent to the first reply byte it received. This includes the mobile network, so it is
   the number the supervisor experiences.

Each turn logs a structured `turn_latency` line; results report p50 and p95, never a single best run.
Turn-taking is tuned with `LIVE_VAD_SILENCE_MS` and `LIVE_VAD_END_SENSITIVITY`. A turn that ends
early is safe because every action is read back and confirmed before it happens (ADR 0002).

## Consequences
- Reported numbers are honest and reproducible, and the gap between server and client values shows
  how much of the wait is network.
- Shorter silence settings make replies faster but can split a slow sentence. Measured on 2 Dec 2026,
  500 ms answered a mid-report pause in every run and lost the spoken correction, while 800 ms kept
  it in every run at p50 955 ms; 800 ms is the default (docs/benchmarks/step2-latency.md). The bench
  pilot (Step 11) re-checks this under machine noise.
