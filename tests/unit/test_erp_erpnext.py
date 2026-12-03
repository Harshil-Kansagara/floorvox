"""ErpNextGateway against a fake ERPNext: checks the exact requests FloorVox sends."""

import json
from datetime import date

import httpx
import pytest

from app.erp.erpnext import ErpNextGateway, FrappeClient
from app.erp.gateway import ErpError
from app.models.erp import DocStatus, MachineStatus


class FakeErpNext:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.workstation_status = "Production"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, method = request.url.path, request.method
        if path == "/api/resource/Company":
            return httpx.Response(200, json={"data": [{"name": "FloorVox Demo", "abbr": "FVD"}]})
        if path == "/api/resource/Stock Entry" and method == "POST":
            return httpx.Response(
                200, json={"data": {"name": "MAT-STE-2026-00001", "docstatus": 0}}
            )
        if path == "/api/resource/Stock Entry/MAT-STE-2026-00001" and method == "GET":
            return httpx.Response(
                200, json={"data": {"name": "MAT-STE-2026-00001", "docstatus": 0}}
            )
        if path == "/api/method/frappe.client.submit":
            doc = json.loads(request.content)["doc"]
            return httpx.Response(200, json={"message": {**doc, "docstatus": 1}})
        if path == "/api/method/frappe.client.cancel":
            return httpx.Response(200, json={"message": None})
        if path == "/api/resource/Material Request" and method == "POST":
            return httpx.Response(
                417,
                json={
                    "exc_type": "ValidationError",
                    "_server_messages": json.dumps(
                        [json.dumps({"message": "<b>Item</b> SPR-X not found"})]
                    ),
                },
            )
        if path == "/api/resource/Workstation/CNC-3":
            if method == "PUT":
                self.workstation_status = json.loads(request.content)["status"]
            return httpx.Response(
                200, json={"data": {"name": "CNC-3", "status": self.workstation_status}}
            )
        return httpx.Response(404, json={})


def gateway(fake: FakeErpNext) -> ErpNextGateway:
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(fake))
    return ErpNextGateway(client)


async def test_batch_transfer_draft_then_submit_then_cancel() -> None:
    fake = FakeErpNext()
    erp = gateway(fake)
    draft = await erp.draft_batch_transfer(
        "FLG-D120", "B-217", 45, "finished", "rejected", "45 rejected"
    )
    assert draft.docstatus == DocStatus.DRAFT
    body = json.loads(fake.requests[1].content)
    row = body["items"][0]
    assert body["stock_entry_type"] == "Material Transfer" and body["company"] == "FloorVox Demo"
    assert (row["s_warehouse"], row["t_warehouse"]) == ("Finished Goods - FVD", "Rejected - FVD")
    assert row["batch_no"] == "B-217" and row["qty"] == 45
    assert fake.requests[0].headers["Authorization"] == "token k:s"

    submitted = await erp.submit(draft)
    assert submitted.docstatus == DocStatus.SUBMITTED
    cancelled = await erp.cancel(submitted)
    assert cancelled.docstatus == DocStatus.CANCELLED


async def test_erpnext_error_message_is_readable() -> None:
    erp = gateway(FakeErpNext())
    with pytest.raises(ErpError, match="^Item SPR-X not found$"):
        await erp.draft_purchase_request("SPR-X", 1, date(2026, 12, 5), "")


async def test_machine_status_round_trip() -> None:
    erp = gateway(FakeErpNext())
    assert await erp.set_machine_status("CNC-3", MachineStatus.PROBLEM) == MachineStatus.PRODUCTION
    assert await erp.machine_status("CNC-3") == MachineStatus.PROBLEM


async def test_item_info_is_cached() -> None:
    fake = FakeErpNext()
    erp = gateway(fake)

    def item_handler(request: httpx.Request) -> httpx.Response:
        fake.requests.append(request)
        return httpx.Response(200, json={"data": {"item_name": "Bearing", "valuation_rate": 10}})

    erp.client._http._transport = httpx.MockTransport(item_handler)
    await erp.item_info("SPR-BRG-7014")
    await erp.item_info("SPR-BRG-7014")
    assert len(fake.requests) == 1
