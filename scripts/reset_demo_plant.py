"""Puts the demo plant back to its starting state, for rehearsals and repeated demos.

Undoes everything FloorVox did in ERPNext, the way a plant would: submitted documents are
cancelled (they stay visible as Cancelled, the audit trail is kept) and drafts are deleted. Only
documents created by FloorVox's own API user are touched, never the seed's opening stock or
anything a person entered. FloorVox's Non Conformance copies are closed (status Cancelled).
Then CNC-3 goes back to Production, and the action log and the incidents are cleared.

    uv run python -m scripts.reset_demo_plant --check      # list what would be reset
    uv run python -m scripts.reset_demo_plant              # reset ERPNext and the action log
    uv run python -m scripts.reset_demo_plant --keep-log   # reset ERPNext only
    uv run python -m scripts.reset_demo_plant --purge      # also delete cancelled documents
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.actions.factory import ActionLedgerFactory
from app.actions.ledger import ActionLedger
from app.core.config import get_settings
from app.erp.demo_plant import ITEMS, MACHINE
from app.erp.erpnext import NON_CONFORMANCE, ErpNextGateway, FrappeClient
from app.erp.gateway import ErpError
from app.incidents.factory import IncidentRepositoryFactory
from app.incidents.repository import IncidentRepository
from app.models.erp import DocStatus, ErpDocRef, MachineStatus

# Document types FloorVox creates, with filters that exclude the seed's opening stock.
FLOORVOX_DOCTYPES = {
    "Stock Entry": [["stock_entry_type", "=", "Material Transfer"]],
    "Material Request": [],
    # Quality records are closed, not deleted: their history stays, and no delete right is needed.
    # Only Open ones: a Resolved record is the history of a verified fix and stays as it is.
    "Non Conformance": [["status", "=", "Open"]],
}
# Skipped with a note (not a failure) if the API user cannot read them, e.g. no Quality role yet.
OPTIONAL_DOCTYPES = {"Non Conformance"}


class DemoPlantReset:
    def __init__(
        self, gateway: ErpNextGateway, client: FrappeClient, dry_run: bool, purge: bool = False
    ) -> None:
        self._erp = gateway
        self._client = client
        self._dry_run = dry_run
        self._purge = purge
        self.lines: list[str] = []

    async def run(self) -> None:
        api_user = await self._client.get_method("frappe.auth.get_logged_user")
        for doctype, extra_filters in FLOORVOX_DOCTYPES.items():
            rows = await self._list(doctype, api_user, ["docstatus", "<", 2], extra_filters)
            # Newest first, so later moves are reversed before the ones they depended on.
            for row in rows:
                await self._reset_doc(
                    ErpDocRef(doctype=doctype, name=row["name"], docstatus=row["docstatus"])
                )
        if self._purge:
            await self._purge_cancelled(api_user)
        status = await self._erp.machine_status(MACHINE)
        if status != MachineStatus.PRODUCTION:
            if not self._dry_run:
                await self._erp.set_machine_status(MACHINE, MachineStatus.PRODUCTION)
            self.lines.append(f"{MACHINE}: {status.value} -> Production")

    async def _list(
        self, doctype: str, owner: str, status_filter: list, extra_filters: list
    ) -> list[dict]:
        try:
            rows = await self._client.get_list(
                doctype,
                [["owner", "=", owner], status_filter, *extra_filters],
                ["name", "docstatus", "creation"],
                limit=500,
            )
        except ErpError as exc:
            if doctype not in OPTIONAL_DOCTYPES:
                raise
            self.lines.append(f"{'skipped':<12} {doctype}: {exc}")
            return []
        return sorted(rows, key=lambda r: r["creation"], reverse=True)

    async def _purge_cancelled(self, owner: str) -> None:
        """Deletes FloorVox's cancelled documents for a clean demo list. Stock is unaffected: a
        cancelled document already has no effect. ERPNext may keep one that others link to."""
        for doctype, extra_filters in FLOORVOX_DOCTYPES.items():
            if doctype in OPTIONAL_DOCTYPES:
                continue
            for row in await self._list(doctype, owner, ["docstatus", "=", 2], extra_filters):
                self.lines.append(f"{'purge':<12} {doctype} {row['name']}")
                if self._dry_run:
                    continue
                try:
                    await self._client.delete(doctype, row["name"])
                except ErpError as exc:
                    self.lines.append(f"{'kept':<12} {doctype} {row['name']}: {exc}")
        if self._dry_run:
            self.lines.append("(documents cancelled above are purged too in a real run)")

    async def _reset_doc(self, ref: ErpDocRef) -> None:
        if ref.doctype == NON_CONFORMANCE:
            await self._close_quality_record(ref)
            return
        verb = "cancel" if ref.docstatus == DocStatus.SUBMITTED else "delete draft"
        self.lines.append(f"{verb:<12} {ref.doctype} {ref.name}")
        if self._dry_run:
            return
        if ref.docstatus == DocStatus.SUBMITTED:
            await self._erp.cancel(ref)
        else:
            await self._erp.discard(ref)

    async def _close_quality_record(self, ref: ErpDocRef) -> None:
        """Marks FloorVox's Non Conformance Cancelled. A refusal is reported, not fatal: quality
        records do not affect stock, so the rest of the reset still runs."""
        self.lines.append(f"{'close':<12} {ref.doctype} {ref.name} (status Cancelled)")
        if self._dry_run:
            return
        try:
            await self._client.update(ref.doctype, ref.name, {"status": "Cancelled"})
        except ErpError as exc:
            self.lines.append(f"{'kept':<12} {ref.doctype} {ref.name}: {exc}")


class FloorVoxRecordsReset:
    """Clears FloorVox's own records in Firestore: the action log and the incidents."""

    def __init__(
        self, ledger: ActionLedger, incidents: IncidentRepository, dry_run: bool = False
    ) -> None:
        self._ledger = ledger
        self._incidents = incidents
        self._dry_run = dry_run

    async def run(self) -> list[str]:
        if self._dry_run:
            return [
                f"would clear the action log ({len(await self._ledger.recent(500))} actions)",
                f"would clear incidents ({len(await self._incidents.recent(500))})",
            ]
        return [
            f"cleared the action log ({await self._ledger.clear()} actions)",
            f"cleared incidents ({await self._incidents.clear()})",
        ]


async def main_async(dry_run: bool, keep_log: bool, purge: bool = False) -> None:
    settings = get_settings()
    gateway = ErpNextGateway.from_settings(settings)
    reset = DemoPlantReset(gateway, gateway.client, dry_run, purge)
    print("Reset demo plant" + ("  [check only]" if dry_run else "") + "\n")
    try:
        await reset.run()
    except ErpError as exc:
        print(f"ERPNext refused a step: {exc}")
        raise SystemExit(1) from None
    finally:
        print(
            "\n".join(f"  {line}" for line in reset.lines) or "  ERPNext already at the start state"
        )
    if not keep_log:
        records = FloorVoxRecordsReset(
            ActionLedgerFactory(settings).build(),
            IncidentRepositoryFactory(settings).build(),
            dry_run,
        )
        print("\n".join(f"  {line}" for line in await records.run()))
    print("\nStock now:")
    for item in ITEMS:
        levels = await gateway.stock_levels(item.code)
        where = ", ".join(
            f"{lvl.warehouse}: {lvl.actual_qty:g}" for lvl in levels if lvl.actual_qty
        )
        print(f"  {item.code:<14} {where or 'none'}")
    print(f"  {MACHINE:<14} status {(await gateway.machine_status(MACHINE)).value}")
    await gateway.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset the FloorVox demo plant")
    parser.add_argument("--check", action="store_true", help="report only, change nothing")
    parser.add_argument(
        "--keep-log", action="store_true", help="keep the Firestore action log and incidents"
    )
    parser.add_argument(
        "--purge",
        action="store_true",
        help="also delete FloorVox's cancelled documents in ERPNext (clean lists for a demo)",
    )
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main_async(args.check, args.keep_log, args.purge))


if __name__ == "__main__":
    main()
