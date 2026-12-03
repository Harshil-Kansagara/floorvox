"""The seed script against a fake ERPNext: creates what is missing, skips what exists."""

import json

import httpx

from app.erp.erpnext import ErpNextGateway, FrappeClient
from scripts.seed_erpnext import DemoPlantSeeder


class FakeSite:
    def __init__(self, existing: set[str]) -> None:
        self.docs = set(existing)
        self.inserted: list[tuple[str, dict]] = []
        self.submitted: list[str] = []
        self.unknown_hsn: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path == "/api/resource/Company":
            return httpx.Response(200, json={"data": [{"name": "FloorVox Demo", "abbr": "FVD"}]})
        if path == "/api/resource/Bin":
            return httpx.Response(200, json={"data": []})
        if path == "/api/method/frappe.client.submit":
            self.submitted.append(json.loads(request.content)["doc"]["name"])
            return httpx.Response(200, json={"message": {"docstatus": 1}})
        parts = path.removeprefix("/api/resource/").split("/")
        if method == "GET" and len(parts) == 2:
            key = f"{parts[0]}/{parts[1]}"
            if key in self.docs:
                return httpx.Response(200, json={"data": {"name": parts[1]}})
            return httpx.Response(404, json={})
        if method == "POST" and len(parts) == 1:
            doc = json.loads(request.content)
            if doc.get("gst_hsn_code") in self.unknown_hsn:
                message = json.dumps({"message": f"Could not find HSN/SAC: {doc['gst_hsn_code']}"})
                return httpx.Response(417, json={"_server_messages": json.dumps([message])})
            self.inserted.append((parts[0], doc))
            name = "MAT-STE-1" if parts[0] == "Stock Entry" else doc.get("item_code", "x")
            self.docs.add(f"{parts[0]}/{name}")
            return httpx.Response(200, json={"data": {"name": name, "docstatus": 0}})
        return httpx.Response(404, json={})


def seeder(site: FakeSite, dry_run: bool = False) -> DemoPlantSeeder:
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    return DemoPlantSeeder(ErpNextGateway(client), client, dry_run)


async def test_seeds_missing_records_and_opening_stock() -> None:
    site = FakeSite(existing={"Warehouse/Quarantine - FVD"})
    run = seeder(site)
    await run.run()
    created_types = [doctype for doctype, _ in site.inserted]
    assert "Warehouse" in created_types and created_types.count("Warehouse") == 1  # Rejected only
    receipt = next(doc for doctype, doc in site.inserted if doctype == "Stock Entry")
    assert receipt["stock_entry_type"] == "Material Receipt"
    flange = next(r for r in receipt["items"] if r["item_code"] == "FLG-D120")
    assert (flange["qty"], flange["batch_no"], flange["t_warehouse"]) == (
        300,
        "B-217",
        "Finished Goods - FVD",
    )
    assert all(r["item_code"] != "SPR-BRG-7014" for r in receipt["items"])  # bearing stays at 0
    assert site.submitted == ["MAT-STE-1"]
    assert "Warehouse Quarantine - FVD" in run.existing
    procedure = next(doc for doctype, doc in site.inserted if doctype == "Quality Procedure")
    assert procedure == {"quality_procedure_name": "FloorVox - Rejected Batch Handling"}


async def test_check_mode_changes_nothing() -> None:
    site = FakeSite(existing=set())
    run = seeder(site, dry_run=True)
    await run.run()
    assert site.inserted == [] and site.submitted == []
    assert "Workstation CNC-3" in run.created


async def test_falls_back_to_an_hsn_code_the_site_knows() -> None:
    site = FakeSite(existing=set())
    site.unknown_hsn = {"340319", "34031900"}
    await seeder(site).run()
    coolant = next(doc for doctype, doc in site.inserted if doc.get("item_code") == "SPR-CLT-5L")
    assert coolant["gst_hsn_code"] == "340399"
