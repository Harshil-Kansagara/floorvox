from fastapi.testclient import TestClient

from app.actions.ledger import InMemoryActionLedger
from app.core.application import FloorVoxApplication
from app.core.config import Settings
from app.erp.memory import InMemoryErpGateway
from app.incidents.repository import InMemoryIncidentRepository


class IdleRunner:
    async def stream(self, queue, user_id, session_id):
        if False:
            yield


async def test_incidents_api_follows_a_confirmed_rejection() -> None:
    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"),
        live_runner=IdleRunner(),
        erp=InMemoryErpGateway(),
        ledger=InMemoryActionLedger(),
        incident_repository=InMemoryIncidentRepository(),
    )
    client = TestClient(app.build())
    assert client.get("/api/incidents").json() == []

    proposal = await app.desk.propose_rejection(None, "CNC-3", "B-217", 45, "chatter marks")
    client.post(f"/api/actions/{proposal.action.id}/confirm")

    incidents = client.get("/api/incidents").json()
    assert len(incidents) == 1 and incidents[0]["status"] == "reported"
    one = client.get(f"/api/incidents/{incidents[0]['id']}").json()
    assert one["defect"] == "chatter marks" and len(one["timeline"]) == 1
    assert client.get("/api/incidents/INC-NOPE").status_code == 404
