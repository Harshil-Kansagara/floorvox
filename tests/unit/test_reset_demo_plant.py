"""The reset script against a fake ERPNext: cancels FloorVox's own documents, newest first."""

import json
from datetime import UTC, datetime

import httpx

from app.erp.erpnext import ErpNextGateway, FrappeClient
from scripts.reset_demo_plant import DemoPlantReset


class FakeSite:
    def __init__(self) -> None:
        self.cancelled: list[str] = []
        self.deleted: list[str] = []
        self.list_filters: list = []
        self.status = "Problem"
        self.quality_forbidden = False
        self.quality_read_only = False
        self.closed: dict[str, str] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path.endswith("get_logged_user"):
            return httpx.Response(200, json={"message": "floorvox-api@example.com"})
        if path == "/api/resource/Stock Entry" and method == "GET":
            filters = json.loads(request.url.params["filters"])
            if ["docstatus", "=", 2] in filters:
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"name": "STE-0", "docstatus": 2, "creation": "2026-12-02 10:00:00"},
                            {"name": "STE-L", "docstatus": 2, "creation": "2026-12-02 11:00:00"},
                        ]
                    },
                )
            self.list_filters.append(filters)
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
        if path == "/api/resource/Non Conformance" and method == "GET":
            if self.quality_forbidden:
                return httpx.Response(403, json={"exc_type": "PermissionError"})
            return httpx.Response(
                200,
                json={"data": [{"name": "QA-NC-1", "docstatus": 0, "creation": "2026-12-03"}]},
            )
        if path == "/api/method/frappe.client.cancel":
            self.cancelled.append(json.loads(request.content)["name"])
            return httpx.Response(200, json={"message": None})
        if method == "DELETE" and path.endswith("/STE-L"):
            return httpx.Response(
                417, json={"exc_type": "LinkExistsError", "exception": "Linked with GL Entry"}
            )
        if method == "DELETE":
            self.deleted.append(path.rsplit("/", 1)[1])
            return httpx.Response(202, json={"message": "ok"})
        if path.startswith("/api/resource/Non Conformance/") and method == "PUT":
            name = path.rsplit("/", 1)[1]
            if self.quality_read_only:
                return httpx.Response(403, json={"exc_type": "PermissionError"})
            self.closed[name] = json.loads(request.content)["status"]
            return httpx.Response(200, json={"data": {"name": name}})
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
    assert site.closed == {"QA-NC-1": "Cancelled"}  # quality record closed, not deleted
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
    assert len(reset.lines) == 5


async def test_records_reset_clears_log_and_incidents_unless_checking() -> None:
    from app.actions.ledger import InMemoryActionLedger
    from app.incidents.repository import InMemoryIncidentRepository
    from app.models.actions import Action, ActionKind
    from app.models.incidents import Incident
    from scripts.reset_demo_plant import FloorVoxRecordsReset

    now = datetime(2026, 12, 3, 10, 42, tzinfo=UTC)
    ledger, incidents = InMemoryActionLedger(), InMemoryIncidentRepository()
    await ledger.save(
        Action(id="ACT-1", kind=ActionKind.HOLD, title="t", read_back="r", proposed_at=now)
    )
    await incidents.save(Incident(id="INC-1", machine="CNC-3", defect="chatter", opened_at=now))

    lines = await FloorVoxRecordsReset(ledger, incidents, dry_run=True).run()
    assert lines == ["would clear the action log (1 actions)", "would clear incidents (1)"]
    assert await incidents.get("INC-1") is not None

    lines = await FloorVoxRecordsReset(ledger, incidents).run()
    assert lines == ["cleared the action log (1 actions)", "cleared incidents (1)"]
    assert await ledger.recent() == [] and await incidents.recent() == []


async def test_purge_deletes_cancelled_documents_and_reports_what_erpnext_keeps() -> None:
    site = FakeSite()
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    reset = DemoPlantReset(ErpNextGateway(client), client, dry_run=False, purge=True)
    await reset.run()
    assert "STE-0" in site.deleted and "STE-L" not in site.deleted
    assert any(line.startswith("kept") and "STE-L" in line for line in reset.lines)


async def test_reset_continues_when_the_quality_module_is_not_readable() -> None:
    site = FakeSite()
    site.quality_forbidden = True
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    reset = DemoPlantReset(ErpNextGateway(client), client, dry_run=False)
    await reset.run()
    assert site.cancelled == ["STE-2", "STE-1"] and site.status == "Production"
    assert any(line.startswith("skipped") and "Non Conformance" in line for line in reset.lines)


async def test_a_refused_quality_record_does_not_stop_the_reset() -> None:
    site = FakeSite()
    site.quality_read_only = True  # e.g. the role may read Non Conformance but not change it
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    reset = DemoPlantReset(ErpNextGateway(client), client, dry_run=False)
    await reset.run()
    assert site.cancelled == ["STE-2", "STE-1"] and site.status == "Production"
    assert any(line.startswith("kept") and "QA-NC-1" in line for line in reset.lines)


async def test_only_open_quality_records_are_closed() -> None:
    site = FakeSite()
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    seen = []
    original = client.get_list

    async def spy(doctype, filters=None, *args, **kwargs):
        if doctype == "Non Conformance":
            seen.append(filters)
        return await original(doctype, filters, *args, **kwargs)

    client.get_list = spy
    await DemoPlantReset(ErpNextGateway(client), client, dry_run=True).run()
    assert ["status", "=", "Open"] in seen[0]  # Resolved records are left as history
