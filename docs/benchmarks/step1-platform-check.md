# Step 1: platform check results

Run on 1 Dec 2026 from a home broadband connection in Jamnagar, Gujarat, against the `floorvox`
Google Cloud project, using `scripts/platform_check.py`. Raw output (`spike_out/`) is not committed:
it contains voice recordings.

## Model availability

| Model | asia-south1 | us-central1 | global |
|---|---|---|---|
| `gemini-3.8-live` | ✅ | ✅ | ❌ not served |
| `gemini-live-2.5-flash-native-audio` (fallback) | ❌ | ✅ | ❌ |
| `gemini-3.8-flash` (text) | ❌ | ❌ | ✅ |
| `gemini-2.5-flash` (text) | ❌ | ❌ | ❌ |

Decision: `LIVE_MODEL=gemini-3.8-live` in `asia-south1`, `TEXT_MODEL=gemini-3.8-flash` in `global`
(see [ADR 0004](../adr/0004-separate-hosting-region-and-model-location.md)).

## Time to first audio (typed prompt, gemini-3.8-live)

Measured from sending the prompt to the first audio chunk, across three runs on the same day.

| Location | Samples (ms) | Median |
|---|---|---|
| asia-south1 | 453, 513, 566, 621, 693, 964, 1209, 2377, 3460 | ~690 ms |
| us-central1 | 901, 939, 1379, 1609, 2854, 2892 | ~1,380 ms |

Single samples swing by seconds on a home connection, so the script now repeats each probe and
recommends by median. Production latency (Cloud Run in asia-south1 to Gemini in asia-south1) is
measured separately in Step 2, as p50/p95 of end of speech to first audio.

Session setup took 2.7–7.6 s. It is paid once per session, so the app opens the Live session when
the screen loads, not when the supervisor starts speaking.

## Recognition of real speech (one speaker, quiet room)

Utterance: "CNC-3 pe batch B-217 mein 40 piece reject… nahi, 45. Chatter marks aa rahe hain."

| Language | Heard | Notes |
|---|---|---|
| Hinglish | "CNC-3 pe batch B-217 mein 40 piece reject hain. 45. Chatter marks aa rahe hain." | All shop terms correct; "nahi" dropped, so the correction is ambiguous without read-back |
| Gujarati | "CNC-3 बैच B-217 माल 40 पीस रिजेक्ट है। नहीं, 45 पीस। चैटर मार्क्स आवे छे।" | Correction and terms caught, but transcribed in Devanagari with Hindi words |

Spoken replies in Hinglish, Hindi and Gujarati sounded natural to a native speaker, and kept the
corrected "45" when given typed input.

## Findings carried into Step 2

1. **Read-back is required, not optional.** With a generic prompt the model acted on the report
   ("alert raise kar raha hoon") without confirming the count.
2. **Pass language hints** (`gu-IN`, `hi-IN`, `en-IN`) and Gujarati shop terms to the transcriber.
3. **End-of-speech detection dominates latency.** Recordings had ~1.1–1.3 s of trailing silence,
   and the reply often started inside it. Tune voice activity detection and measure from the real
   end of speech, with send and receive running concurrently.
4. **Input level matters.** Recordings peaked around −32 dBFS; keep the phone 15–20 cm away for
   the noise tests.
