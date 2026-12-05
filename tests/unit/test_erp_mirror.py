"""Incidents copied to ERPNext as Non Conformance records, in the background."""

from datetime import UTC, datetime, timedelta

import httpx

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.erpnext import ErpNextGateway, FrappeClient
from app.erp.gateway import ErpError
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.erp_mirror import NonConformanceMirror
from app.incidents.repository import FirestoreIncidentRepository, InMemoryIncidentRepository
from app.models.erp import ErpDocRef
from app.models.incidents import Incident, NonConformanceRecord
from app.policy.engine import PolicyEngine
from tests.unit.test_firestore_ledger import FakeClient


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 3, 10, 42, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


class CountingErp(InMemoryErpGateway):
    def __init__(self, failures: int = 0) -> None:
        super().__init__()
        self.calls = 0
        self.failures = failures

    async def record_non_conformance(self, record, existing):
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise ErpError("Not permitted: Non Conformance")
        return await super().record_non_conformance(record, existing)


def make(erp: InMemoryErpGateway):
    repo = InMemoryIncidentRepository()
    mirror = NonConformanceMirror(erp, repo)
    clock = Clock()
    incidents = IncidentDesk(repo, clock=clock, mirror=mirror)
    desk = ActionDesk(
        erp, InMemoryActionLedger(), PolicyEngine(), ActionEvents(), clock, incidents=incidents
    )
    return desk, incidents, mirror


async def yes(desk: ActionDesk, result) -> None:
    assert result.ok, result.message
    await desk.confirm(result.action.id, "supervisor (voice)", "haan")


async def test_one_non_conformance_follows_the_incident_to_resolved() -> None:
    erp = InMemoryErpGateway()
    desk, incidents, mirror = make(erp)
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    await mirror.drain()
    incident = await incidents.open_for_machine("CNC-3")
    assert incident.erp_ref.doctype == "Non Conformance" and incident.erp_error is None
    record = erp.non_conformances[incident.erp_ref.name]
    assert record.subject == f"{incident.id}: chatter marks on CNC-3" and not record.resolved

    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce load", 10, 0, ""))
    await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 3))
    await yes(desk, await desk.propose_fix("s", "CNC-3", "replace bearing", 10, 0, ""))
    await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 0))
    await mirror.drain()

    assert list(erp.non_conformances) == [incident.erp_ref.name]  # updated, never duplicated
    record = erp.non_conformances[incident.erp_ref.name]
    assert record.resolved
    assert (
        "reduce load" in record.corrective_action and "failed: 3 of 10" in record.corrective_action
    )
    assert "passed: 0 of 10" in record.corrective_action
    assert "Reopened" in record.details and "Closed" in record.details


async def test_a_burst_of_changes_becomes_few_erp_writes() -> None:
    erp = CountingErp()
    desk, _, mirror = make(erp)
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    await yes(desk, await desk.propose_hold("s", "CNC-3", "B-217", "reject rate 15%"))
    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce load", 10, 0, ""))
    await mirror.drain()
    assert erp.calls <= 2  # three incident changes while the first copy was still running


async def test_erp_refusal_is_recorded_and_the_next_change_retries() -> None:
    erp = CountingErp(failures=1)
    desk, incidents, mirror = make(erp)
    await yes(desk, await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"))
    await mirror.drain()
    failed = await incidents.open_for_machine("CNC-3")
    assert failed.erp_ref is None and "Not permitted" in failed.erp_error

    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce load", 10, 0, ""))
    await mirror.drain()
    healed = await incidents.open_for_machine("CNC-3")
    assert healed.erp_ref is not None and healed.erp_error is None


async def test_lifecycle_save_never_wipes_the_erp_link() -> None:
    repo = InMemoryIncidentRepository()
    incident = Incident(id="INC-1", machine="CNC-3", defect="chatter", opened_at=datetime.now(UTC))
    await repo.save(incident)
    stale_copy = await repo.get("INC-1")  # IncidentDesk read this before the mirror finished
    await repo.set_erp_link("INC-1", ErpDocRef(doctype="Non Conformance", name="NC-1"), None)
    await repo.save(stale_copy)
    assert (await repo.get("INC-1")).erp_ref.name == "NC-1"


async def test_firestore_save_merges_and_leaves_erp_fields_to_the_mirror() -> None:
    client = FakeClient()
    repo = FirestoreIncidentRepository(client)
    incident = Incident(id="INC-1", machine="CNC-3", defect="chatter", opened_at=datetime.now(UTC))
    await repo.save(incident)
    store = client.collections["incidents"].store
    assert "erp_ref" not in store["INC-1"]
    await repo.set_erp_link("INC-1", ErpDocRef(doctype="Non Conformance", name="NC-1"), None)
    await repo.save(incident)
    assert store["INC-1"]["erp_ref"]["name"] == "NC-1"


class FakeQualityModule:
    def __init__(self, existing: list[dict]) -> None:
        self.existing = existing
        self.sent: list[tuple[str, str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        import json

        path, method = request.url.path, request.method
        if path == "/api/resource/Non Conformance" and method == "GET":
            return httpx.Response(200, json={"data": self.existing})
        body = json.loads(request.content) if request.content else {}
        self.sent.append((method, path, body))
        return httpx.Response(200, json={"data": {"name": "QA-NC-00007", **body}})


RECORD = NonConformanceRecord(
    subject="INC-ABC123: chatter marks on CNC-3",
    details="<ul></ul>",
    corrective_action="<ol></ol>",
    resolved=True,
)


async def test_erpnext_creates_against_the_floorvox_procedure() -> None:
    site = FakeQualityModule(existing=[])
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    ref = await ErpNextGateway(client).record_non_conformance(RECORD, None)
    method, path, body = site.sent[0]
    assert (method, path) == ("POST", "/api/resource/Non Conformance")
    assert body["procedure"] == "FloorVox - Rejected Batch Handling"
    assert body["status"] == "Resolved" and body["subject"] == RECORD.subject
    assert ref.name == "QA-NC-00007"


async def test_erpnext_updates_the_copy_it_finds_by_subject() -> None:
    site = FakeQualityModule(existing=[{"name": "QA-NC-00003"}])
    client = FrappeClient("https://erp.test", "k", "s", transport=httpx.MockTransport(site))
    ref = await ErpNextGateway(client).record_non_conformance(RECORD, None)
    assert site.sent[0][:2] == ("PUT", "/api/resource/Non Conformance/QA-NC-00003")
    assert ref.name == "QA-NC-00003"


async def test_a_cancelled_incident_is_cancelled_in_erpnext_too() -> None:
    erp = InMemoryErpGateway()
    desk, incidents, mirror = make(erp)
    proposal = await desk.propose_rejection("s", "CNC-3", "B-217", 15, "chatter marks")
    await yes(desk, proposal)
    await desk.undo(proposal.action.id, "supervisor (voice)")
    await mirror.drain()
    (record,) = erp.non_conformances.values()
    assert record.cancelled and not record.resolved


async def test_console_decisions_answer_after_the_erp_copy_is_written() -> None:
    from fastapi.testclient import TestClient

    from app.core.application import FloorVoxApplication
    from app.core.config import Settings

    class SlowErp(InMemoryErpGateway):
        async def record_non_conformance(self, record, existing):
            import asyncio

            await asyncio.sleep(0.2)
            return await super().record_non_conformance(record, existing)

    erp = SlowErp()
    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"),
        erp=erp,
        ledger=InMemoryActionLedger(),
        incident_repository=InMemoryIncidentRepository(),
    )
    client = TestClient(app.build())
    proposal = await app.desk.propose_rejection(None, "CNC-3", "B-217", 45, "chatter marks")
    assert client.post(f"/api/actions/{proposal.action.id}/confirm").status_code == 200
    assert len(erp.non_conformances) == 1  # written before the click was answered
