# ADR 0007: Deterministic policy and checked consent between the agent and the ERP

- Status: Accepted (3 Dec 2026)

## Context
The floor agent is a language model. It understands Hinglish and Gujarati well, but it can mishear
("pachaas" vs "paanch sau"), and it decides by itself when to call a tool. FloorVox writes to the
plant's ERP, so a model's guess must never become a stock movement or a purchase by itself.

## Decision
Every write goes through `ActionDesk` (`app/actions/desk.py`), and the agent's tools are thin
wrappers over it:

1. **Policy first.** `PolicyEngine` checks each proposal with plain rules before any ERP draft
   exists: a rejection cannot exceed the batch's pieces in Finished Goods (read live from the ERP), a
   reject rate above 5% leads to a hold proposal, a purchase above ₹5,000 needs the plant lead. A
   refused proposal comes back to the agent as a question for the supervisor, with nothing drafted.
2. **Draft and read back.** An allowed proposal creates an ERP draft and an action in the log; the
   agent reads it back and the screen shows the same facts on a confirmation card.
3. **Consent is checked, not assumed.** `confirm_action` commits only if the supervisor's own words
   since FloorVox's last reply contain a clear yes and no "no" (`ConsentTracker`, Hinglish, Hindi and
   Gujarati). Mixed answers ("haan nahi") and tag questions ("theek hai na") are not a yes. Tapping
   HAAN on the card is an explicit yes and is logged as a tap.
4. **Everything is logged.** Each action records who decided, how (voice or tap) and the exact words,
   in Firestore. Committed actions can be undone for 2 minutes, which cancels their ERP documents.

## Consequences
- Read-back compliance can be measured from the log: every committed action has a recorded consent.
- A slow transcript can make the consent check miss a real "haan"; the tool waits up to 1.5 s, then
  asks the supervisor to say haan or tap HAAN. Nothing is committed on a guess.
- Plant rules are code with tests today; a per-plant rules screen is future work.
