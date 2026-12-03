# ADR 0008: Incident lifecycle driven by confirmed actions, closed only by a measured trial

- Status: Accepted (3 Dec 2026)

## Context
A rejection is the start of a problem, not the end of one. The supervisor holds the batch, tries a
fix, runs a few pieces, and only then knows whether the fix worked. If the first fix does not work,
the problem must come back instead of being marked solved. A language model saying "the fix worked"
is not evidence, so the close or reopen decision cannot belong to the agent.

## Decision
1. **One incident per machine, opened by a confirmed rejection.** `IncidentDesk`
   (`app/incidents/desk.py`) listens to `ActionDesk`. When an action is committed or undone, the
   incident moves: rejection → Reported, hold → On hold, fix agreed → Action approved, trial
   recorded → Verifying, then Closed or Reopened.
2. **Fixes, trial results and releases are actions.** They go through the same propose → read back
   → yes → commit path as stock moves (`fix`, `verification`, `release` kinds), so each step
   has the supervisor's recorded consent, shows a card with HAAN / NAHI, and can be undone.
3. **Success criteria are fixed before the trial.** A fix is agreed together with how many trial
   pieces to run and how many may still be defective (default 10 and 0). The criteria are stored on
   the fix and shown on the card.
4. **Code decides close or reopen.** `OutcomeVerifier` compares the recorded trial with the agreed
   criteria. The agent only reports the result it is given. A failed trial reopens the incident; a
   second reopen escalates it to the plant lead.
5. **Release only after a passed trial, and only if something is held.** `propose_release` is
   refused unless the machine's latest incident is Closed, and refused when the batch has no
   pieces in Quarantine and the machine is already in Production. On commit it moves the held pieces from Quarantine back to Finished Goods and
   sets the workstation to Production in ERPNext.
6. **Stored in Firestore** (`incidents` collection), next to the action log; in memory for tests.
   A copy is kept in ERPNext's Quality module (ADR 0009).
7. **"Fix", not "work order".** In ERPNext a Work Order is a production order; FloorVox's
   corrective steps are called fixes (FX-01, FX-02) so the two are never confused.

## Consequences
- The console shows each incident's stages, the fixes tried with their results, and a timeline with
  who decided each step. The deck's reopen story (reduce load fails 3 of 10, bearing replaced passes
  0 of 10, batch released) runs end to end in `tests/unit/test_incidents.py`.
- Trial results are reported by voice; FloorVox does not read them from the machine. Connecting a
  gauge or the machine's own counter is future work.
- One open incident per machine keeps the voice flow simple ("CNC-3 ka fix"). Two unrelated defects
  on the same machine at once share an incident.
