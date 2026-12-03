import asyncio
from types import SimpleNamespace

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.policy.consent import ConsentTracker
from app.policy.engine import PolicyEngine
from app.tools.plant_toolkit import PlantToolkit

CTX = SimpleNamespace(session=SimpleNamespace(id="s1"))


def make() -> tuple[PlantToolkit, ConsentTracker, InMemoryErpGateway]:
    erp, consent = InMemoryErpGateway(), ConsentTracker()
    desk = ActionDesk(erp, InMemoryActionLedger(), PolicyEngine(), ActionEvents())
    return PlantToolkit(desk, erp, consent), consent, erp


async def test_confirm_needs_the_supervisors_yes() -> None:
    tools, consent, erp = make()
    proposal = await tools.report_rejection("cnc-3", "b-217", 45, "chatter marks", CTX)
    assert proposal["ok"] and proposal["read_back"].startswith("CNC-3, batch B-217")

    consent.agent_spoke("s1")  # read-back
    consent.heard("s1", "theek hai na")  # ambiguous tag question: not a yes
    refused = await tools.confirm_action(proposal["action_id"], CTX)
    assert not refused["ok"] and "not heard clearly" in refused["message"]
    assert await erp.batch_qty("B-217", "rejected") == 0

    await asyncio.sleep(0.01)
    consent.agent_spoke("s1")  # FloorVox asks again
    await asyncio.sleep(0.01)
    consent.heard("s1", "हां।")
    done = await tools.confirm_action(proposal["action_id"], CTX)
    assert done["status"] == "committed"
    assert await erp.batch_qty("B-217", "rejected") == 45


async def test_wrong_quantity_comes_back_as_a_question_not_a_draft() -> None:
    tools, _, _ = make()
    result = await tools.report_rejection("CNC-3", "B-217", 500, "chatter marks", CTX)
    assert result == {"ok": False, "message": result["message"]}
    assert "only 300" in result["message"]


async def test_spare_stock_by_name() -> None:
    tools, _, _ = make()
    bearing = await tools.check_spare_stock("spindle bearing")
    assert bearing["item_code"] == "SPR-BRG-7014" and bearing["in_stock"] == 0
    inserts = await tools.check_spare_stock("insert")
    assert inserts["in_stock"] == 40
    assert not (await tools.check_spare_stock("gearbox"))["found"]


async def test_purchase_goes_to_plant_lead() -> None:
    tools, consent, _ = make()
    proposal = await tools.request_spare_part("bearing", 1, "worn on CNC-3", CTX)
    assert proposal["needs_plant_lead_approval"]
    consent.heard("s1", "હા")
    result = await tools.confirm_action(proposal["action_id"], CTX)
    assert result["status"] == "needs_approval"


async def test_plant_overview_lists_what_the_erp_has() -> None:
    tools, _, _ = make()
    overview = await tools.plant_overview()
    assert overview["machines"] == {"CNC-3": "Production"}
    assert overview["batches"]["B-217"]["pieces"]["finished"] == 300
    assert overview["spare_parts"]["Spindle bearing 7014"] == 0
    assert overview["spare_parts"]["Carbide insert CNMG 120408"] == 40


async def test_unknown_batch_is_reported_without_a_draft() -> None:
    tools, _, _ = make()
    result = await tools.report_rejection("CNC-3", "B-999", 10, "burr", CTX)
    assert not result["ok"] and "B-999 does not exist" in result["message"]


# Incident tools


def make_with_incidents() -> tuple[PlantToolkit, ConsentTracker, InMemoryErpGateway]:
    erp, consent = InMemoryErpGateway(), ConsentTracker()
    incidents = IncidentDesk(InMemoryIncidentRepository())
    desk = ActionDesk(
        erp, InMemoryActionLedger(), PolicyEngine(), ActionEvents(), incidents=incidents
    )
    return PlantToolkit(desk, erp, consent, incidents), consent, erp


async def say_yes(tools: PlantToolkit, consent: ConsentTracker, proposal: dict) -> dict:
    assert proposal["ok"], proposal["message"]
    consent.agent_spoke("s1")  # the read-back
    await asyncio.sleep(0.01)
    consent.heard("s1", "haan")
    return await tools.confirm_action(proposal["action_id"], CTX)


async def reject_45(tools: PlantToolkit, consent: ConsentTracker) -> None:
    proposal = await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    await say_yes(tools, consent, proposal)


async def test_incident_status_lists_fixes_and_their_results() -> None:
    tools, consent, _ = make_with_incidents()
    assert (await tools.incident_status("cnc-3"))["open"] is False
    await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    await say_yes(tools, consent, await tools.propose_fix("cnc-3", "reduce load", 10, 0, CTX))
    await say_yes(tools, consent, await tools.report_trial_result("cnc-3", 10, 3, CTX))
    status = await tools.incident_status("cnc-3")
    assert status["open"] and status["status"] == "reopened" and status["reopen_count"] == 1
    assert status["fixes"] == [
        {
            "work_order": status["fixes"][0]["work_order"],
            "fix": "reduce load",
            "criteria": "10 trial pieces, at most 0 with chatter marks",
            "result": "failed (3 of 10 defective)",
        }
    ]


async def test_confirmed_trial_tells_the_agent_the_verifiers_decision() -> None:
    tools, consent, _ = make_with_incidents()
    await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    await say_yes(tools, consent, await tools.propose_fix("CNC-3", "reduce load", 10, 0, CTX))
    failed = await say_yes(tools, consent, await tools.report_trial_result("CNC-3", 10, 3, CTX))
    assert failed["incident"]["status"] == "reopened"
    assert "did not meet the agreed criteria" in failed["message"]

    await say_yes(tools, consent, await tools.propose_fix("CNC-3", "change insert", 10, 0, CTX))
    escalated = await say_yes(tools, consent, await tools.report_trial_result("CNC-3", 10, 1, CTX))
    assert "escalated to the plant lead" in escalated["message"]

    await say_yes(tools, consent, await tools.propose_fix("CNC-3", "replace bearing", 10, 0, CTX))
    passed = await say_yes(tools, consent, await tools.report_trial_result("CNC-3", 10, 0, CTX))
    assert passed["incident"]["status"] == "closed"
    assert "Offer to release" in passed["message"]


async def test_trial_is_not_recorded_without_a_yes() -> None:
    tools, consent, _ = make_with_incidents()
    await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    await say_yes(tools, consent, await tools.propose_fix("CNC-3", "reduce load", 10, 0, CTX))
    trial = await tools.report_trial_result("CNC-3", 10, 0, CTX)
    consent.agent_spoke("s1")
    await asyncio.sleep(0.01)
    consent.heard("s1", "ruko")
    refused = await tools.confirm_action(trial["action_id"], CTX)
    assert not refused["ok"]
    assert (await tools.incident_status("CNC-3"))["status"] == "action_approved"


async def test_release_is_refused_until_the_fix_passes() -> None:
    tools, consent, erp = make_with_incidents()
    await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    await say_yes(
        tools, consent, await tools.propose_hold("CNC-3", "B-217", "reject rate 15%", CTX)
    )
    refused = await tools.propose_release("cnc-3", "b-217", CTX)
    assert refused == {"ok": False, "message": refused["message"]}
    assert "only after a fix passes" in refused["message"]

    await say_yes(tools, consent, await tools.propose_fix("CNC-3", "replace bearing", 10, 0, CTX))
    await say_yes(tools, consent, await tools.report_trial_result("CNC-3", 10, 0, CTX))
    release = await tools.propose_release("cnc-3", "b-217", CTX)
    assert release["read_back"].startswith("Release batch B-217 (255 pieces")
    done = await say_yes(tools, consent, release)
    assert done["status"] == "committed"
    assert await erp.batch_qty("B-217", "finished") == 255


async def test_incident_status_without_an_incident_desk() -> None:
    tools, _, _ = make()
    assert (await tools.incident_status("CNC-3"))["open"] is False
