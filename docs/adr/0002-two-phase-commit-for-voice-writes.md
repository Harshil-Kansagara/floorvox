# ADR 0002: Two-phase commit for every voice-initiated write

- Status: Accepted (28 Nov 2026)

## Context
Speech on a noisy shop floor can be misheard. A wrong hold or purchase has real cost.

## Decision
Every write is `propose_*` (pending action with an idempotency key) followed by `confirm(pending_id)`
after a spoken and on-screen read-back. Only the confirm tool is blocking. Committed actions can be
undone within an undo window via a compensating transaction.

## Consequences
- The model can never commit directly; deterministic code owns the ledger.
- Every action has an audit trail: utterance, fields, policy result, read-back, confirmer, latency.
