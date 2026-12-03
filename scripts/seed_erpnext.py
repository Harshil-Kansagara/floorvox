"""Seeds ERPNext with the FloorVox demo plant. Safe to run again: existing records are skipped.

Creates, under the site's company:
- warehouses Quarantine and Rejected (for held batches and rejected pieces),
- the finished part "Flange, Dia 120" (tracked by batch) and batch B-217 with 300 pieces,
- spare parts with opening stock (the spindle bearing deliberately at 0),
- workstation CNC-3 (CNC lathe, Bay 4) in Production.

    uv run python -m scripts.seed_erpnext          # create what is missing
    uv run python -m scripts.seed_erpnext --check  # report only, change nothing

Demo values only; see app/erp/demo_plant.py.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.core.config import get_settings
from app.erp.demo_plant import (
    ITEMS,
    MACHINE,
    MACHINE_DESCRIPTION,
    NEW_WAREHOUSES,
    QUALITY_PROCEDURE,
    WAREHOUSES,
    DemoItem,
)
from app.erp.erpnext import ErpNextGateway, FrappeClient
from app.erp.gateway import ErpError


class DemoPlantSeeder:
    def __init__(self, gateway: ErpNextGateway, client: FrappeClient, dry_run: bool) -> None:
        self._erp = gateway
        self._client = client
        self._dry_run = dry_run
        self.created: list[str] = []
        self.existing: list[str] = []

    async def run(self) -> None:
        company, abbr = await self._erp.company()
        print(f"Company: {company} ({abbr}){'  [check only]' if self._dry_run else ''}\n")
        for role in NEW_WAREHOUSES:
            await self._warehouse(role, abbr, company)
        for item in ITEMS:
            await self._item(item)
            if item.batch:
                await self._batch(item)
        await self._opening_stock()
        await self._workstation()
        await self._quality_procedure()

    async def _warehouse(self, role: str, abbr: str, company: str) -> None:
        name = f"{WAREHOUSES[role]} - {abbr}"
        await self._ensure(
            "Warehouse",
            name,
            {
                "warehouse_name": WAREHOUSES[role],
                "company": company,
                "parent_warehouse": f"All Warehouses - {abbr}",
            },
        )

    async def _item(self, item: DemoItem) -> None:
        codes = (item.hsn_code, *item.hsn_alternatives)
        for i, hsn in enumerate(codes):
            try:
                await self._ensure("Item", item.code, self._item_doc(item, hsn))
                return
            except ErpError as exc:
                if "HSN" not in str(exc) or i == len(codes) - 1:
                    raise
                print(f"  HSN {hsn} not on this site, trying {codes[i + 1]}")

    @staticmethod
    def _item_doc(item: DemoItem, hsn: str) -> dict:
        return {
            "item_code": item.code,
            "item_name": item.name,
            "item_group": item.item_group,
            "stock_uom": item.uom,
            "is_stock_item": 1,
            "valuation_rate": item.valuation_rate,
            "has_batch_no": 1 if item.batch else 0,
            "gst_hsn_code": hsn,
            "description": f"{item.name} (FloorVox demo item)",
        }

    async def _batch(self, item: DemoItem) -> None:
        await self._ensure("Batch", item.batch, {"batch_id": item.batch, "item": item.code})

    async def _workstation(self) -> None:
        await self._ensure(
            "Workstation",
            MACHINE,
            {
                "workstation_name": MACHINE,
                "production_capacity": 1,
                "status": "Production",
                "description": MACHINE_DESCRIPTION,
            },
        )

    async def _quality_procedure(self) -> None:
        """Every Non Conformance needs a Quality Procedure; FloorVox files incidents under this."""
        await self._ensure(
            "Quality Procedure",
            QUALITY_PROCEDURE,
            {"quality_procedure_name": QUALITY_PROCEDURE},
        )

    async def _opening_stock(self) -> None:
        """One Material Receipt for every item whose stock is still empty."""
        rows = []
        for item in ITEMS:
            if not item.opening_qty:
                continue
            if any(level.actual_qty for level in await self._erp.stock_levels(item.code)):
                self.existing.append(f"Opening stock {item.code}")
                continue
            row = {
                "item_code": item.code,
                "qty": item.opening_qty,
                "t_warehouse": await self._erp.warehouse(item.warehouse),
                "basic_rate": item.valuation_rate,
            }
            if item.batch:
                row |= {"batch_no": item.batch, "use_serial_batch_fields": 1}
            rows.append(row)
        if not rows:
            return
        label = "Opening stock " + ", ".join(f"{r['item_code']} x{r['qty']:g}" for r in rows)
        if self._dry_run:
            self.created.append(label)
            return
        company, _ = await self._erp.company()
        doc = await self._client.insert(
            "Stock Entry",
            {
                "stock_entry_type": "Material Receipt",
                "company": company,
                "remarks": "FloorVox demo plant opening stock",
                "items": rows,
            },
        )
        await self._client.call(
            "frappe.client.submit", doc=await self._client.get_doc("Stock Entry", doc["name"])
        )
        self.created.append(f"{label} ({doc['name']})")

    async def _ensure(self, doctype: str, name: str, doc: dict) -> None:
        if await self._client.get_doc(doctype, name) is not None:
            self.existing.append(f"{doctype} {name}")
            return
        if self._dry_run:
            self.created.append(f"{doctype} {name}")
            return
        await self._client.insert(doctype, doc)
        self.created.append(f"{doctype} {name}")


async def main_async(dry_run: bool) -> None:
    gateway = ErpNextGateway.from_settings(get_settings())
    client = gateway.client
    seeder = DemoPlantSeeder(gateway, client, dry_run)
    try:
        await seeder.run()
    except ErpError as exc:
        print(f"\nERPNext refused a step: {exc}")
        if "Serial / Batch" in str(exc):
            print(
                "Fix: Stock Settings > Serial & Batch Item > tick 'Activate Serial / Batch No for"
                " Item' and 'Use Serial / Batch Fields', then save."
            )
        if "Quality" in str(exc) or "PermissionError" in str(exc) or "Not permitted" in str(exc):
            print(
                "Fix: give the FloorVox API user the 'Quality Manager' role (User > Roles), so it"
                " can create Quality Procedures and Non Conformances. Never System Manager."
            )
        print("Nothing after that step was created. Fix the cause and run the script again.")
        raise SystemExit(1) from None
    finally:
        for line in seeder.existing:
            print(f"  {'exists':<12} {line}")
        verb = "would create" if dry_run else "created"
        for line in seeder.created:
            print(f"  {verb:<12} {line}")
        await gateway.aclose()
    levels = await _summary()
    print("\nStock now:\n" + levels)


async def _summary() -> str:
    gateway = ErpNextGateway.from_settings(get_settings())
    lines = []
    try:
        for item in ITEMS:
            levels = await gateway.stock_levels(item.code)
            where = ", ".join(f"{lvl.warehouse}: {lvl.actual_qty:g}" for lvl in levels) or "none"
            lines.append(f"  {item.code:<14} {where}")
        lines.append(f"  {MACHINE:<14} status {(await gateway.machine_status(MACHINE)).value}")
    except ErpError as exc:
        lines.append(f"  (could not read: {exc})")
    finally:
        await gateway.aclose()
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the FloorVox demo plant into ERPNext")
    parser.add_argument("--check", action="store_true", help="report what would be created")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main_async(args.check))


if __name__ == "__main__":
    main()