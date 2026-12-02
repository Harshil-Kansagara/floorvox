# Step 2: voice latency through the deployed service

Run on 2 Dec 2026 with `scripts/latency_probe.py` against the Cloud Run service in `asia-south1`
(`gemini-3.8-live` in `asia-south1`), from a home broadband connection in Jamnagar, Gujarat.
Quiet room, one speaker, 10 runs per setting. Raw results:
[`vad500`](../../eval/results/latency-20261202-152820-vad500.json),
[`vad800-hinglish`](../../eval/results/latency-20261202-170001-vad800-hinglish.json),
[`vad800-gujarati`](../../eval/results/latency-20261202-170311-vad800-gujarati.json).

Latency is **end of speech → first byte of reply audio on the client**, network included
([ADR 0005](../adr/0005-measure-latency-from-end-of-speech.md)).

## Results

| Language | `LIVE_VAD_SILENCE_MS` | Reply after full report, p50 / p95 | Answered the mid-report pause | Read-back count |
|---|---|---|---|---|
| Hinglish | 500 | 756 / 841 ms | 10 of 10 runs | **40** in 10 of 10 (correction lost) |
| Hinglish | **800** | **952 / 965 ms** | 0 of 10 runs | **45** in 10 of 10 (correct) |
| Gujarati | **800** | **913 / 966 ms** | 0 of 10 runs | **45** in 10 of 10 (correct) |

## The recordings

The same report in each language: "CNC-3 pe batch B-217 mein 40 piece reject… 45. Chatter marks
aa rahe hain." / "…40 પીસ રિજેક્ટ થયા છે. નહીં, 45 પીસ. ચેટર માર્ક્સ આવે છે…". The supervisor pauses
before the correction (0.75 s in Hinglish, 0.6 s in Gujarati). Pausing before a correction is normal
speech, so this is the case the turn-taking setting has to get right.

## What happened at 500 ms

FloorVox started replying in the pause ("CNC-3, batch…"), was interrupted when the supervisor carried
on, and the first word after the pause ("45") was lost in the hand-over. The final read-back said 40
pieces. The read-back would let the supervisor correct it, but a wrong read-back costs a full extra
turn and erodes trust.

At 800 ms FloorVox waited through the pause, heard the whole report and read back 45 pieces in every
run, still under one second at p95 in both languages.

## Languages

With the transcription hints `hi-IN,gu-IN,en-IN`, Gujarati speech is transcribed in Gujarati script,
including the correction "નહીં, 45". In Step 1, without hints, the same speech came back in Devanagari
mixed with Hindi words. Replies confirm in the supervisor's language ("Sahi hai?" / "બરાબર છે?") and
keep shop terms (batch, reject, chatter marks) as spoken.

## Server and client agree

| Language | Client p50 | Server p50 |
|---|---|---|
| Hinglish | 952 ms | 1,020 ms |
| Gujarati | 913 ms | 903 ms |

Gemini did not send its end-of-speech signal in the 800 ms runs, so the server marks the end of
speech by loudness. An earlier fixed loudness threshold cut off the quiet last word of the Gujarati
recording and overstated the server figure by ~0.5 s; the threshold now adapts to each speaker (a
tenth of their recent peak, above the background), and both figures agree within ~70 ms.

## Decision

`LIVE_VAD_SILENCE_MS=800` is the default. A correct first read-back is worth 0.2 s.

## Caveats

- Quiet room, one speaker, one recording per language. Machine noise, more speakers and longer
  pauses are tested in the bench pilot (Step 11), which also reports read-back accuracy.
- p95 of ~965 ms leaves little headroom; a slower mobile network can push replies past 1 s.
