# ADR 0001: Python only, one Cloud Run service

- Status: Accepted (28 Nov 2026)

## Context
ADK's live bidi-streaming support is most mature in Python. The team is one developer with eight days.

## Decision
All backend code (agents, tools, policy, mock plant systems, simulator) is Python in a single FastAPI
service on Cloud Run. The PWA is static files served by the same service.

## Consequences
- One language, one deploy, one log stream. Fast to build and debug.
- Mock plant systems are in-process modules, not separate services; they can be split out later behind the same interfaces.
