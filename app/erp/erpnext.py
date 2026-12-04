from __future__ import annotations

import json
import logging
import re
from datetime import date
from typing import Any

import httpx

from app.core.config import Settings
from app.erp.demo_plant import QUALITY_PROCEDURE, WAREHOUSES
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

logger = logging.getLogger("floorvox.erp")

NON_CONFORMANCE = "Non Conformance"


class FrappeClient:
    """Thin async wrapper over Frappe's REST API with token auth and readable errors."""
    
    def __init__(
        self,
        url: str,
        api_key: str,
        api_secret: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self._http = httpx.AsyncClient(
            base_url=self.url,
            headers={
                "Authorization": f"token {api_key}:{api_secret}",
                "Accept": "application/json",
            },
            timeout=20,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get_doc(self, doctype: str, name: str) -> dict | None:
        response = await self._http.get(f"/api/resource/{doctype}/{name}")
        if response.status_code == 404:
            return None
        return self._data(response)

    async def get_list(
        self,
        doctype: str,
        filters: list | None = None,
        fields: list[str] | None = None,
        limit: int = 100,
    ) -> list[dict]:
        params = {
            "filters": json.dumps(filters or []),
            "fields": json.dumps(fields or ["name"]),
            "limit_page_length": limit,
        }
        return self._data(await self._http.get(f"/api/resource/{doctype}", params=params))

    async def insert(self, doctype: str, doc: dict) -> dict:
        return self._data(await self._http.post(f"/api/resource/{doctype}", json=doc))

    async def update(self, doctype: str, name: str, values: dict) -> dict:
        return self._data(await self._http.put(f"/api/resource/{doctype}/{name}", json=values))

    async def delete(self, doctype: str, name: str) -> None:
        self._check(await self._http.delete(f"/api/resource/{doctype}/{name}"))

    async def call(self, method: str, **params: Any) -> Any:
        response = await self._http.post(f"/api/method/{method}", json=params)
        return self._check(response).json().get("message")

    async def get_method(self, method: str, **params: Any) -> Any:
        response = await self._http.get(f"/api/method/{method}", params=params)
        return self._check(response).json().get("message")

    def _data(self, response: httpx.Response) -> Any:
        return self._check(response).json()["data"]

    @staticmethod
    def _check(response: httpx.Response) -> httpx.Response:
        if response.is_success:
            return response
        raise ErpError(FrappeClient.error_message(response))

    @staticmethod
    def error_message(response: httpx.Response) -> str:
        """Frappe puts the human-readable reason in _server_messages; fall back to the type."""
        try:
            body = response.json()
        except ValueError:
            return f"ERPNext HTTP {response.status_code}"
        for raw in json.loads(body.get("_server_messages", "[]") or "[]"):
            message = json.loads(raw).get("message", "") if raw.startswith("{") else raw
            text = re.sub(r"<[^>]+>", "", message).strip()
            if text:
                return text
        return (
            body.get("exception") or body.get("exc_type") or f"ERPNext HTTP {response.status_code}"
        )


class ErpNextGateway(ErpGateway):
    """FloorVox actions mapped to ERPNext documents (ADR 0006)."""

    def __init__(self, client: FrappeClient, company: str = "") -> None:
        self._client = client
        self._company = company
        self._abbr = ""
        self._items: dict[str, ItemInfo] = {}
        self._batch_items: dict[str, str] = {}

    @classmethod
    def from_settings(cls, settings: Settings) -> ErpNextGateway:
        client = FrappeClient(
            settings.erpnext_url,
            settings.erpnext_api_key.get_secret_value(),
            settings.erpnext_api_secret.get_secret_value(),
        )
        return cls(client, settings.erpnext_company)

    @property
    def client(self) -> FrappeClient:
        return self._client

    async def aclose(self) -> None:
        await self._client.aclose()

    # Company context

    async def company(self) -> tuple[str, str]:
        """Company name and abbreviation; warehouses are named "<name> - <abbr>"."""
        if not self._abbr:
            filters = [["name", "=", self._company]] if self._company else []
            rows = await self._client.get_list("Company", filters, ["name", "abbr"], limit=1)
            if not rows:
                raise ErpError("No company found in ERPNext; finish the setup wizard first.")
            self._company, self._abbr = rows[0]["name"], rows[0]["abbr"]
        return self._company, self._abbr

    async def warehouse(self, role: str) -> str:
        _, abbr = await self.company()
        return f"{WAREHOUSES[role]} - {abbr}"

    # Reads

    async def status(self) -> ErpStatus:
        try:
            user = await self._client.get_method("frappe.auth.get_logged_user")
            company, _ = await self.company()
            return ErpStatus(
                connected=True, backend="erpnext", url=self._client.url, user=user, company=company
            )
        except (ErpError, httpx.HTTPError) as exc:
            return ErpStatus(
                connected=False, backend="erpnext", url=self._client.url, error=str(exc)[:200]
            )

    async def stock_levels(self, item_code: str) -> list[StockLevel]:
        rows = await self._client.get_list(
            "Bin",
            [["item_code", "=", item_code]],
            ["item_code", "warehouse", "actual_qty", "projected_qty"],
        )
        return [StockLevel(**row) for row in rows]

    async def batch_qty(self, batch: str, warehouse_role: str) -> float:
        qty = await self._client.get_method(
            "erpnext.stock.doctype.batch.batch.get_batch_qty",
            batch_no=batch,
            warehouse=await self.warehouse(warehouse_role),
        )
        if isinstance(qty, list):  # some versions return per-warehouse rows
            return float(sum(row.get("qty", 0) for row in qty))
        return float(qty or 0)

    async def batch_item(self, batch: str) -> str:
        if batch not in self._batch_items:
            doc = await self._client.get_doc("Batch", batch)
            if doc is None:
                raise ErpError(f"Batch {batch} does not exist in ERPNext.")
            self._batch_items[batch] = doc["item"]
        return self._batch_items[batch]

    async def item_info(self, item_code: str) -> ItemInfo:
        if item_code not in self._items:
            doc = await self._client.get_doc("Item", item_code)
            if doc is None:
                raise ErpError(f"Item {item_code} does not exist in ERPNext.")
            self._items[item_code] = ItemInfo(
                code=item_code,
                name=doc.get("item_name") or item_code,
                valuation_rate=float(doc.get("valuation_rate") or 0),
            )
        return self._items[item_code]

    async def machines(self) -> dict[str, MachineStatus]:
        rows = await self._client.get_list("Workstation", fields=["name", "status"])
        return {row["name"]: MachineStatus(row.get("status") or "Production") for row in rows}

    async def batches(self) -> dict[str, str]:
        rows = await self._client.get_list(
            "Batch", [["disabled", "=", 0]], ["name", "item"], limit=200
        )
        self._batch_items.update({row["name"]: row["item"] for row in rows})
        return {row["name"]: row["item"] for row in rows}

    async def machine_status(self, machine: str) -> MachineStatus:
        doc = await self._client.get_doc("Workstation", machine)
        if doc is None:
            raise ErpError(f"Machine {machine} is not set up in ERPNext.")
        return MachineStatus(doc.get("status") or MachineStatus.PRODUCTION)

    # Drafts

    async def draft_batch_transfer(
        self, item_code: str, batch: str, qty: float, from_role: str, to_role: str, remark: str
    ) -> ErpDocRef:
        company, _ = await self.company()
        doc = await self._client.insert(
            "Stock Entry",
            {
                "stock_entry_type": "Material Transfer",
                "company": company,
                "remarks": remark,
                "items": [
                    {
                        "item_code": item_code,
                        "qty": qty,
                        "s_warehouse": await self.warehouse(from_role),
                        "t_warehouse": await self.warehouse(to_role),
                        "batch_no": batch,
                        "use_serial_batch_fields": 1,
                    }
                ],
            },
        )
        return self._ref("Stock Entry", doc)

    async def draft_purchase_request(
        self, item_code: str, qty: float, required_by: date, remark: str
    ) -> ErpDocRef:
        company, _ = await self.company()
        doc = await self._client.insert(
            "Material Request",
            {
                "material_request_type": "Purchase",
                "company": company,
                "transaction_date": date.today().isoformat(),
                "schedule_date": required_by.isoformat(),
                "items": [
                    {
                        "item_code": item_code,
                        "qty": qty,
                        "schedule_date": required_by.isoformat(),
                        "warehouse": await self.warehouse("stores"),
                        "description": remark,
                    }
                ],
            },
        )
        return self._ref("Material Request", doc)

    # Lifecycle

    async def submit(self, ref: ErpDocRef) -> ErpDocRef:
        doc = await self._client.get_doc(ref.doctype, ref.name)
        if doc is None:
            raise ErpError(f"{ref.doctype} {ref.name} no longer exists in ERPNext.")
        submitted = await self._client.call("frappe.client.submit", doc=doc)
        logger.info("ERP submit", extra={"fields": {"doctype": ref.doctype, "name": ref.name}})
        return self._ref(ref.doctype, submitted)

    async def discard(self, ref: ErpDocRef) -> None:
        await self._client.delete(ref.doctype, ref.name)

    async def cancel(self, ref: ErpDocRef) -> ErpDocRef:
        await self._client.call("frappe.client.cancel", doctype=ref.doctype, name=ref.name)
        logger.info("ERP cancel", extra={"fields": {"doctype": ref.doctype, "name": ref.name}})
        return ref.model_copy(update={"docstatus": DocStatus.CANCELLED})

    async def set_machine_status(self, machine: str, status: MachineStatus) -> MachineStatus:
        previous = await self.machine_status(machine)
        await self._client.update("Workstation", machine, {"status": status.value})
        return previous

    async def record_non_conformance(
        self, record: NonConformanceRecord, existing: str | None
    ) -> ErpDocRef:
        values = {
            "subject": record.subject,
            "procedure": QUALITY_PROCEDURE,
            "status": "Cancelled"
            if record.cancelled
            else ("Resolved" if record.resolved else "Open"),
            "details": record.details,
            "corrective_action": record.corrective_action,
        }
        name = existing
        if name is None:  # the subject carries the incident ID, so a retry finds the first copy
            found = await self._client.get_list(
                NON_CONFORMANCE, [["subject", "=", record.subject]], ["name"], limit=1
            )
            name = found[0]["name"] if found else None
        if name is None:
            name = (await self._client.insert(NON_CONFORMANCE, values))["name"]
        else:
            await self._client.update(NON_CONFORMANCE, name, values)
        return ErpDocRef(doctype=NON_CONFORMANCE, name=name)

    @staticmethod
    def _ref(doctype: str, doc: dict) -> ErpDocRef:
        return ErpDocRef(
            doctype=doctype, name=doc["name"], docstatus=DocStatus(doc.get("docstatus", 0))
        )