# ADR 0004: Separate hosting region from model locations

- Status: Accepted (29 Nov 2026), updated 1 Dec 2026 with Step 1 results

## Context
FloorVox's users are in India, so Cloud Run and Firestore run in `asia-south1` (Mumbai).
Gemini models are served only from some locations, and each model can differ.

## Decision
Separate settings for the Cloud Run / Firestore region (`asia-south1`, fixed), the Live model
location (`GOOGLE_CLOUD_LOCATION`) and the text model location (`TEXT_MODEL_LOCATION`), chosen by
the Step 1 platform check (`scripts/platform_check.py`).

Step 1 (1 Dec 2026) found `gemini-3.8-live` served in `asia-south1` with a median of ~690 ms to
first audio, against ~1,380 ms from `us-central1`. `gemini-3.8-flash` (text) is served only from `global`.

## Consequences
- Voice traffic and data at rest both stay in India; only text calls (summaries, knowledge
  answers, which are not latency-critical) go to the `global` endpoint.
- Either location can be changed by configuration alone if model availability changes.
