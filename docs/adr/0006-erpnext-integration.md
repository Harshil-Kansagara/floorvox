# ADR 0006: ERPNext integration through an ERP gateway

- Status: Accepted (2 Dec 2026)

## Context
The evaluation panel asked FloorVox to move from mocked plant APIs to live ERP and inventory
integrations. Indian MSME machine shops use a range of systems (ERPNext, Tally, Odoo, spreadsheets),
so the voice agent must not depend on one ERP's API. The demo site runs ERPNext v16 (Frappe 16.61);
its document fields were read from the live site with `scripts/erpnext_check.py`.

## Decision
FloorVox talks to an `ErpGateway` interface (`app/erp/gateway.py`). `ErpNextGateway` implements it
over the Frappe REST API; `InMemoryErpGateway` implements the same behaviour for tests and offline
demos. A Tally or Odoo adapter would be another implementation.

| FloorVox action | ERPNext document |
|---|---|
| Rejected pieces | Stock Entry, Material Transfer of the pieces to the **Rejected** warehouse |
| Batch hold | Stock Entry, Material Transfer of the batch to the **Quarantine** warehouse |
| Machine hold | Workstation status → **Problem** (previous status kept for undo) |
| Spare part stock | Bin: actual quantity per warehouse (read-only) |
| Purchase of a spare | Material Request, type Purchase |

Every write uses ERPNext's own document lifecycle as FloorVox's two-phase commit (ADR 0002): the
proposal is a **Draft** shown in the read-back, "haan" **submits** it, "nahi" deletes the draft, and
undo **cancels** the submitted document. Machine status has no draft, so it is written only after
confirmation and undone by restoring the previous status.

FloorVox uses a dedicated API user with shop-floor roles only (no System Manager), and no custom
fields: holds and rejections use warehouses and the standard Workstation status.

## Not used
- **Maintenance Visit** requires a customer; it records service visits to customers, not repairs of
  the plant's own machines. FloorVox keeps its maintenance work orders in Firestore and links them to
  the ERP documents they use (purchase request, stock moves).
- **Quality Inspection** requires a reference document and is deferred; the rejection's Stock Entry is
  the auditable record for now.

## Consequences
- Every confirmed action is visible to the plant's accountants and storekeepers in the ERP they
  already use, and an undo leaves a cancelled document rather than a silent edit.
- Stock rules (no negative stock, batch tracking) are enforced by ERPNext itself.
- ERPNext calls add network time to confirmation, not to the voice reply: the read-back is spoken
  while the draft is created.
