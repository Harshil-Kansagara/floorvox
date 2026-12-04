# ADR 0009: Incidents mirrored to ERPNext as Non Conformance records

- Status: Accepted (3 Dec 2026)

## Context
The incident lifecycle (ADR 0008) lives in FloorVox: Firestore and the console. The plant's quality
team works in ERPNext, and the hackathon panel asked for live ERP integration. Stock moves, purchase
requests and machine status already go to ERPNext; the incident itself (what went wrong, which
fixes were tried, whether the last one was verified) did not.

ERPNext's Quality module has a Non Conformance document: filed against a Quality Procedure, with a
status of Open, Resolved or Cancelled, and fields for corrective and preventive actions. ERPNext's
Work Order is a production order and does not fit a corrective fix.

## Decision
1. **One Non Conformance per incident**, under the Quality Procedure "FloorVox - Rejected Batch
   Handling" that the seed creates. Subject: "INC-…: chatter marks on CNC-3". Details: machine,
   batch, defect, status, reopen count and the timeline. Corrective Action: each fix with its
   agreed criteria and trial result. Status: Open, then Resolved when the verifier closes it.
2. **FloorVox stays the source of truth.** `NonConformanceMirror` copies the latest state after
   every incident change. ERPNext is not read back.
3. **In the background.** The copy never delays the supervisor's reply. Changes that arrive while a
   copy is running are folded into the next one, so a burst of changes is one or two writes.
4. **Failures are visible and self-healing.** If ERPNext refuses (for example, the API user lacks
   the Quality Manager role), the console shows the reason on the incident and the next change
   retries. The subject carries the incident ID, so a retry finds an existing copy instead of
   creating a second one.
5. **Only the mirror writes the link.** The incident's `erp_ref` and `erp_error` are written by the
   mirror alone; lifecycle saves leave them untouched, so concurrent writes cannot lose the link.

## Consequences
- The quality team sees every FloorVox incident in Quality › Non Conformance, with the full story.
- Edits made by people to a FloorVox Non Conformance are overwritten at the incident's next change.
  Preventive Action is never written, so people can use it freely.
- The demo reset closes FloorVox's Non Conformance copies (status Cancelled) instead of deleting
  them, so no delete right is needed and the quality history stays; the Quality Procedure stays.
- The API user needs the Quality Manager role; `scripts.erpnext_check` verifies the fields FloorVox
  writes exist on the site.
