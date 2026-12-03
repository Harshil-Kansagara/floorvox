"""The reset script against a fake ERPNext: cancels FloorVox's own documents, newest first."""

import json

import httpx

from app.erp.erpnext import ErpNextGateway, FrappeClient
from scripts.reset_demo_plant import DemoPlantReset


class FakeSite:
    def __init__(self) -> None:
        self.cancelled: list[str] = []
        self.deleted: list[str] = []
        self.list_filters: list = []
        self.status = "Problem"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path.endswith("get_logged_user"):
            return httpx.Response(200, json={"message": "floorvox-api@example.com"})
        if path == "/api/resource/Stock Entry" and method == "GET":
            self.list_filters.append(json.loads(request.url.params["filters"]))
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "STE-1", "docstatus": 1, "creation": "2026-12-03 10:42:00"},
                        {"name": "STE-2", "docstatus": 1, "creation": "2026-12-03 10:43:00"},
                        {"name": "STE-3", "docstatus": 0, "creation": "2026-12-03 10:44:00"},
                    ]
                },
            )
        if path == "/api/resource/Material Request" and method == "GET":
            return httpx.Response(200, json={"data": []})
        if path == "/api/method/frappe.client.cancel":
            self.cancelled.append(json.loads(request.content)["name"])
            return httpx.Response(200, json={"message": None})
        if method == "DELETE":
            self.deleted.append(path.rsplit("/", 1)[1])
            return httpx.Response(202, json={"message": "ok"})
        if path == "/api/resource/Workstation/CNC-3":
            if method == "PUT":
                self.status = json.loads(request.content)["status"]
            return httpx.Response(200, json={"data": {"name": "CNC-3", "status": self.status}})
        return httpx.Response(404, json={})


async def test_reset_cancels_newest_first_and_restores_machine() -> None:
    site = FakeSite()
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    await DemoPlantReset(ErpNextGateway(client), client, dry_run=False).run()
    assert site.deleted == ["STE-3"]
    assert site.cancelled == ["STE-2", "STE-1"]
    assert site.status == "Production"
    filters = site.list_filters[0]
    assert ["owner", "=", "floorvox-api@example.com"] in filters
    assert ["stock_entry_type", "=", "Material Transfer"] in filters  # never the opening stock


async def test_check_mode_changes_nothing() -> None:
    site = FakeSite()
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    reset = DemoPlantReset(ErpNextGateway(client), client, dry_run=True)
    await reset.run()
    assert site.cancelled == [] and site.deleted == [] and site.status == "Problem"
    assert len(reset.lines) == 4
