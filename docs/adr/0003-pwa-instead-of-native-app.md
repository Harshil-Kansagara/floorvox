# ADR 0003: Progressive web app instead of a native app

- Status: Accepted (28 Nov 2026)

## Context
Supervisors use Android phones; plant heads use desktops. Judges must be able to open the demo from a link.

## Decision
One mobile-first PWA served by the backend: phone voice screen and desktop action log.

## Consequences
- No app store, one codebase, installable on Android Chrome with microphone access.
- A native Android app stays on the roadmap if field pilots need offline or background audio.
