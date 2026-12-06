from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from app.erp.demo_plant import ITEMS, MACHINE, WAREHOUSES
from app.erp.gateway import ErpError, ErpGateway
from app.models.erp import (
    DocStatus,
    ErpDocRef,
    ErpStatus,
    ItemInfo,
    MachineStatus,
    StockLevel,
)
from app.models.incidents import NonConformanceRecord


@dataclass
class _Doc:
    ref: ErpDocRef
    item_code: str
    qty: float
    batch: str | None = None
    from_wh: str | None = None
    to_wh: str | None = None
    remark: str = ""
    extra: dict = field(default_factory=dict)


class InMemoryErpGateway(ErpGateway):
    """Starts with the demo plant's opening stock. Stock moves only when a document is submitted."""

    ABBR = "DEMO"

    def __init__(self) -> None:
        self._stock: dict[tuple[str, str, str | None], float] = defaultdict(float)
        self._docs: dict[str, _Doc] = {}
        self._counters: dict[str, int] = defaultdict(int)
        self._machines = {MACHINE: MachineStatus.PRODUCTION}
        self.non_conformances: dict[str, NonConformanceRecord] = {}
        for item in ITEMS:
            if item.opening_qty:
                self._stock[(item.code, item.warehouse, item.batch)] += item.opening_qty

    def warehouse(self, role: str) -> str:
        return f"{WAREHOUSES[role]} - {self.ABBR}"

    # Reads

    async def status(self) -> ErpStatus:
        return ErpStatus(connected=True, backend="in-memory", company="Demo plant")

    async def stock_levels(self, item_code: str) -> list[StockLevel]:
        totals: dict[str, float] = defaultdict(float)
        for (code, role, _), qty in self._stock.items():
            if code == item_code:
                totals[role] += qty
        return [
            StockLevel(item_code=item_code, warehouse=self.warehouse(role), actual_qty=qty)
            for role, qty in totals.items()
        ]

    async def batch_qty(self, batch: str, warehouse_role: str) -> float:
        return sum(
            qty
            for (_, role, b), qty in self._stock.items()
            if b == batch and role == warehouse_role
        )

    async def batch_item(self, batch: str) -> str:
        for item in ITEMS:
            if item.batch == batch:
                return item.code
        raise ErpError(f"Batch {batch} does not exist in ERPNext.")

    async def item_info(self, item_code: str) -> ItemInfo:
        for item in ITEMS:
            if item.code == item_code:
                return ItemInfo(code=item.code, name=item.name, valuation_rate=item.valuation_rate)
        raise ErpError(f"Item {item_code} does not exist in ERPNext.")

    def add_machine(self, machine: str) -> None:
        self._machines[machine] = MachineStatus.PRODUCTION

    async def machines(self) -> dict[str, MachineStatus]:
        return dict(self._machines)

    async def batches(self) -> dict[str, str]:
        return {item.batch: item.code for item in ITEMS if item.batch}

    async def machine_status(self, machine: str) -> MachineStatus:
        if machine not in self._machines:
            raise ErpError(f"Machine {machine} is not set up in ERPNext.")
        return self._machines[machine]

    # Drafts

    async def draft_batch_transfer(
        self, item_code: str, batch: str, qty: float, from_role: str, to_role: str, remark: str
    ) -> ErpDocRef:
        return self._new(
            "Stock Entry",
            item_code,
            qty,
            batch=batch,
            from_wh=from_role,
            to_wh=to_role,
            remark=remark,
        )

    async def draft_purchase_request(
        self, item_code: str, qty: float, required_by: date, remark: str
    ) -> ErpDocRef:
        return self._new(
            "Material Request", item_code, qty, remark=remark, extra={"required_by": required_by}
        )

    # Lifecycle

    async def submit(self, ref: ErpDocRef) -> ErpDocRef:
        doc = self._get(ref, DocStatus.DRAFT)
        if doc.ref.doctype == "Stock Entry":
            available = self._stock[(doc.item_code, doc.from_wh, doc.batch)]
            if available < doc.qty:
                raise ErpError(
                    f"Insufficient stock: {available:g} of {doc.item_code} in batch {doc.batch}."
                )
            self._move(doc, doc.from_wh, doc.to_wh)
        doc.ref = doc.ref.model_copy(update={"docstatus": DocStatus.SUBMITTED})
        return doc.ref

    async def discard(self, ref: ErpDocRef) -> None:
        self._get(ref, DocStatus.DRAFT)
        del self._docs[ref.name]

    async def cancel(self, ref: ErpDocRef) -> ErpDocRef:
        doc = self._get(ref, DocStatus.SUBMITTED)
        if doc.ref.doctype == "Stock Entry":
            self._move(doc, doc.to_wh, doc.from_wh)
        doc.ref = doc.ref.model_copy(update={"docstatus": DocStatus.CANCELLED})
        return doc.ref

    async def set_machine_status(self, machine: str, status: MachineStatus) -> MachineStatus:
        previous = await self.machine_status(machine)
        self._machines[machine] = status
        return previous

    async def record_non_conformance(
        self, record: NonConformanceRecord, existing: str | None
    ) -> ErpDocRef:
        name = existing or next(
            (n for n, r in self.non_conformances.items() if r.subject == record.subject), None
        )
        if name is None:
            name = f"QA-NC-{len(self.non_conformances) + 1:05d}"
        self.non_conformances[name] = record
        return ErpDocRef(doctype="Non Conformance", name=name)

    # Helpers

    def _new(self, doctype: str, item_code: str, qty: float, **fields) -> ErpDocRef:
        if qty <= 0:
            raise ErpError("Quantity must be more than zero.")
        prefix = {"Stock Entry": "MAT-STE", "Material Request": "MAT-MR"}[doctype]
        self._counters[prefix] += 1
        ref = ErpDocRef(doctype=doctype, name=f"{prefix}-DEMO-{self._counters[prefix]:05d}")
        self._docs[ref.name] = _Doc(ref=ref, item_code=item_code, qty=qty, **fields)
        return ref

    def _get(self, ref: ErpDocRef, expected: DocStatus) -> _Doc:
        doc = self._docs.get(ref.name)
        if doc is None:
            raise ErpError(f"{ref.doctype} {ref.name} no longer exists.")
        if doc.ref.docstatus != expected:
            raise ErpError(
                f"{ref.name} is {doc.ref.docstatus.name.lower()}, not {expected.name.lower()}."
            )
        return doc

    def _move(self, doc: _Doc, source: str, target: str) -> None:
        self._stock[(doc.item_code, source, doc.batch)] -= doc.qty
        self._stock[(doc.item_code, target, doc.batch)] += doc.qty
