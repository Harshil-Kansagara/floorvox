from fastapi.testclient import TestClient

from app.actions.ledger import InMemoryActionLedger
from app.core.application import FloorVoxApplication
from app.core.config import Settings
from app.erp.memory import InMemoryErpGateway


class IdleRunner:
    async def stream(self, queue, user_id, session_id):
        if False:
            yield


def make():
    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"),
        live_runner=IdleRunner(),
        erp=InMemoryErpGateway(),
        ledger=InMemoryActionLedger(),
    )
    return app, TestClient(app.build())


async def test_tap_haan_commits_and_log_lists_it() -> None:
    app, client = make()
    proposal = await app.desk.propose_rejection(None, "CNC-3", "B-217", 45, "chatter marks")
    response = client.post(f"/api/actions/{proposal.action.id}/confirm")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed" and body["consent"] == "tap: HAAN"
    assert body["decided_by"] == "supervisor (tap)"
    log = client.get("/api/actions").json()
    assert [row["id"] for row in log] == [proposal.action.id]


async def test_plant_lead_approves_purchase_and_double_decision_is_refused() -> None:
    app, client = make()
    proposal = await app.desk.propose_purchase(None, "SPR-BRG-7014", 1, "bearing worn")
    client.post(f"/api/actions/{proposal.action.id}/confirm")
    approved = client.post(f"/api/actions/{proposal.action.id}/approve").json()
    assert approved["status"] == "committed" and "approved by plant lead" in approved["decided_by"]
    again = client.post(f"/api/actions/{proposal.action.id}/approve")
    assert again.status_code == 409
