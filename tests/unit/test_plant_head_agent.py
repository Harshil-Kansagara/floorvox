"""The plant head's agent for Gemini Enterprise: read-only tools over FloorVox's own data."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.agents.plant_head_agent import PlantHeadAgentFactory
from app.core.config import Settings
from app.erp.memory import InMemoryErpGateway
from app.policy.consent import ConsentTracker
from app.policy.engine import PolicyEngine
from app.tools.plant_head_toolkit import PlantHeadToolkit
from app.tools.plant_toolkit import PlantToolkit
from scripts.plant_head_agent import PlantHeadAgentDeployer

CTX = SimpleNamespace(session=SimpleNamespace(id="s1"))
SETTINGS = Settings(_env_file=None, app_env="test")


async def plant_with_one_closed_loop() -> PlantHeadToolkit:
    """The voice side writes; the plant head's toolkit reads the same stores."""
    head = PlantHeadToolkit(SETTINGS)
    head._connect()
    ledger = head._figures._ledger
    consent = ConsentTracker()
    desk = ActionDesk(
        InMemoryErpGateway(), ledger, PolicyEngine(), ActionEvents(), incidents=head._incidents
    )
    floor = PlantToolkit(desk, InMemoryErpGateway(), consent, head._incidents)

    async def yes(proposal: dict) -> dict:
        consent.agent_spoke("s1")
        await asyncio.sleep(0.01)
        consent.heard("s1", "haan")
        return await floor.confirm_action(proposal["action_id"], CTX)

    rejected = await yes(await floor.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX))
    await yes(rejected["next_proposal"])
    await yes(await floor.propose_fix("change insert", 10, 0, CTX, machine="CNC-3"))
    await yes(await floor.report_trial_result(10, 4, CTX))  # failed: reopened
    await yes(await floor.propose_fix("replace spindle bearing", 10, 0, CTX, machine="CNC-3"))
    await yes(await floor.report_trial_result(10, 0, CTX))
    return head


async def test_history_shows_what_failed_and_what_passed() -> None:
    head = await plant_with_one_closed_loop()
    history = await head.incident_history(machine="cnc-3", defect="chatter")
    assert history["count"] == 1
    row = history["incidents"][0]
    assert row["id"].startswith("INC-") and row["status"] == "closed" and row["reopened"] == 1
    assert [f["result"].split(" ")[0] for f in row["fixes"]] == ["failed", "passed"]
    assert (await head.incident_history(machine="CNC-9"))["count"] == 0


async def test_numbers_shift_and_documents() -> None:
    head = await plant_with_one_closed_loop()
    numbers = await head.quality_loop_numbers()
    assert numbers["incidents_closed"] == 1 and numbers["first_time_fix_rate"] == 0.0
    assert numbers["pieces_contained"] == 255

    shift = await head.shift_report()
    assert shift["figures"]["rejected_pieces"] == 45 and "45 pieces rejected" in shift["english"]

    docs = await head.search_plant_documents("lockout steps before working on the machine")
    assert docs["found"] and any(p["cite"].startswith("SOP-MT-02") for p in docs["passages"])
    learned = await head.search_plant_documents("chatter marks spindle bearing")
    assert any(p["cite"].startswith("INC-") for p in learned["passages"])  # its own fix


def test_the_agent_is_read_only_and_deployable() -> None:
    import cloudpickle

    agent = PlantHeadAgentFactory(SETTINGS).build()
    names = {tool.__name__ for tool in agent.tools}
    assert names == {
        "search_plant_documents",
        "incident_history",
        "quality_loop_numbers",
        "shift_report",
    }
    assert "cannot change anything" in agent.instruction
    cloudpickle.dumps(agent)  # Agent Runtime pickles it: no live clients inside


def test_registration_request_for_gemini_enterprise() -> None:
    settings = Settings(
        _env_file=None,
        google_cloud_project="floorvox-demo",
        plant_head_agent_resource="projects/floorvox-demo/locations/asia-south1/reasoningEngines/42",
        gemini_enterprise_app_id="floorvox-ge",
    )
    url, body, headers = PlantHeadAgentDeployer(settings).registration()
    assert url == (
        "https://discoveryengine.googleapis.com/v1alpha/projects/floorvox-demo/locations/global/"
        "collections/default_collection/engines/floorvox-ge/assistants/default_assistant/agents"
    )
    engine = body["adkAgentDefinition"]["provisionedReasoningEngine"]["reasoningEngine"]
    assert engine.endswith("/reasoningEngines/42") and headers["X-Goog-User-Project"]

    us = Settings(_env_file=None, **{**settings.model_dump(), "gemini_enterprise_location": "us"})
    assert (
        PlantHeadAgentDeployer(us)
        .registration()[0]
        .startswith(
            "https://us-discoveryengine.googleapis.com/v1alpha/projects/floorvox-demo/locations/us/"
        )
    )
    with pytest.raises(SystemExit, match="GEMINI_ENTERPRISE_APP_ID"):
        PlantHeadAgentDeployer(Settings(_env_file=None)).registration()


def test_requirements_are_pinned_and_iam_is_listed() -> None:
    deployer = PlantHeadAgentDeployer(Settings(_env_file=None, google_cloud_project="p"))
    reqs = deployer.requirements()
    assert any(r.startswith("google-cloud-aiplatform[agent_engines,adk]==") for r in reqs)
    assert all("==" in r for r in reqs)
    commands = deployer.iam_commands("123")
    assert any("gcp-sa-aiplatform-re" in c and "datastore.viewer" in c for c in commands)
    assert any("gcp-sa-discoveryengine" in c and "aiplatform.user" in c for c in commands)
    with pytest.raises(ValueError, match="not a project number"):
        deployer.iam_commands("floorvox-demo")


def test_register_reports_errors(monkeypatch) -> None:
    import google.auth

    class Creds:
        token = "t"

        def refresh(self, request):
            pass

    monkeypatch.setattr(google.auth, "default", lambda scopes: (Creds(), "p"))
    settings = Settings(
        _env_file=None,
        google_cloud_project="p",
        plant_head_agent_resource="projects/p/locations/asia-south1/reasoningEngines/1",
        gemini_enterprise_app_id="app",
    )
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["Authorization"]
        return httpx.Response(200, json={"name": "agents/77"})

    agent = PlantHeadAgentDeployer(settings).register(httpx.MockTransport(handler))
    assert agent["name"] == "agents/77" and seen["auth"] == "Bearer t"
    assert seen["body"]["displayName"] == "FloorVox"

    failing = httpx.MockTransport(lambda r: httpx.Response(403, text="PERMISSION_DENIED"))
    with pytest.raises(SystemExit, match="403"):
        PlantHeadAgentDeployer(settings).register(failing)


def test_ask_deployed_keeps_the_client_and_joins_the_text(monkeypatch) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        google_cloud_project="p",
        plant_head_agent_resource="projects/p/locations/asia-south1/reasoningEngines/1",
    )
    deployer = PlantHeadAgentDeployer(settings)

    class Remote:
        def stream_query(self, user_id, message):
            assert message == "Rate?"
            yield {"content": {"parts": [{"text": "FTFR "}]}}
            yield {"content": {"parts": [{"function_call": {}}, {"text": "is 80%."}]}}
            yield {"actions": {}}

    class Client:
        agent_engines = SimpleNamespace(get=lambda name: Remote())

    monkeypatch.setattr(deployer, "_client", lambda: Client())
    assert deployer.ask_deployed("Rate?") == "FTFR is 80%."


def test_connections_are_made_again_in_a_new_event_loop() -> None:
    """Agent Runtime's stream_query runs each question in a fresh loop; clients from a closed
    loop fail with "Event loop is closed", so the toolkit reconnects."""
    head = PlantHeadToolkit(SETTINGS)
    asyncio.run(head.incident_history(machine="CNC-3"))
    first = head._incidents
    asyncio.run(head.quality_loop_numbers())
    assert head._incidents is not first

    async def two_questions_one_loop() -> bool:
        await head.incident_history()
        same = head._incidents
        await head.shift_report()
        return head._incidents is same

    assert asyncio.run(two_questions_one_loop())
