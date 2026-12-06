import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.models.erp import MachineStatus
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
    assert not result["ok"] and "does not match a batch" in result["message"]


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
    await say_yes(
        tools, consent, await tools.propose_fix("reduce load", 10, 0, CTX, machine="cnc-3")
    )
    proposal = await tools.report_trial_result(10, 3, CTX, machine="cnc-3")
    await say_yes(tools, consent, proposal)
    status = await tools.incident_status("cnc-3")
    assert status["open"] and status["status"] == "reopened" and status["reopen_count"] == 1
    assert status["fixes"] == [
        {
            "fix_id": status["fixes"][0]["fix_id"],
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
    await say_yes(
        tools, consent, await tools.propose_fix("reduce load", 10, 0, CTX, machine="CNC-3")
    )
    failed = await say_yes(
        tools, consent, await tools.report_trial_result(10, 3, CTX, machine="CNC-3")
    )
    assert failed["incident"]["status"] == "reopened"
    assert "did not meet the agreed criteria" in failed["message"]

    await say_yes(
        tools, consent, await tools.propose_fix("change insert", 10, 0, CTX, machine="CNC-3")
    )
    escalated = await say_yes(
        tools, consent, await tools.report_trial_result(10, 1, CTX, machine="CNC-3")
    )
    assert "escalated to the plant lead" in escalated["message"]

    await say_yes(
        tools, consent, await tools.propose_fix("replace bearing", 10, 0, CTX, machine="CNC-3")
    )
    passed = await say_yes(
        tools, consent, await tools.report_trial_result(10, 0, CTX, machine="CNC-3")
    )
    assert passed["incident"]["status"] == "closed"
    assert "nothing to release" in passed["message"]  # no hold in this story


async def test_trial_is_not_recorded_without_a_yes() -> None:
    tools, consent, _ = make_with_incidents()
    await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    await say_yes(
        tools, consent, await tools.propose_fix("reduce load", 10, 0, CTX, machine="CNC-3")
    )
    trial = await tools.report_trial_result(10, 0, CTX, machine="CNC-3")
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
    refused = await tools.propose_release(CTX, machine="cnc-3", batch="b-217")
    assert refused == {"ok": False, "message": refused["message"]}
    assert "only after a fix has passed" in refused["message"]

    await say_yes(
        tools, consent, await tools.propose_fix("replace bearing", 10, 0, CTX, machine="CNC-3")
    )
    proposal = await tools.report_trial_result(10, 0, CTX, machine="CNC-3")
    await say_yes(tools, consent, proposal)
    release = await tools.propose_release(CTX, machine="cnc-3", batch="b-217")
    assert release["read_back"].startswith("Release batch B-217 (255 pieces")
    done = await say_yes(tools, consent, release)
    assert done["status"] == "committed"
    assert await erp.batch_qty("B-217", "finished") == 255


async def test_incident_status_without_an_incident_desk() -> None:
    tools, _, _ = make()
    assert (await tools.incident_status("CNC-3"))["open"] is False


async def test_machine_and_batch_come_from_the_open_incident_when_not_named() -> None:
    tools, consent, erp = make_with_incidents()
    unclear = await tools.propose_fix("reduce load", 10, 0, CTX)
    assert not unclear["ok"] and "Ask which machine" in unclear["message"]

    await reject_45(tools, consent)
    hold = await tools.propose_hold("CNC-3", "B-217", "reject rate 15%", CTX)
    await say_yes(tools, consent, hold)
    status = await tools.incident_status()
    assert status["open"] and status["machine"] == "CNC-3"
    fix = await tools.propose_fix("replace bearing", 10, 0, CTX)
    assert fix["read_back"].startswith("Fix on CNC-3")
    await say_yes(tools, consent, fix)
    await say_yes(tools, consent, await tools.report_trial_result(10, 0, CTX))
    release = await tools.propose_release(CTX)  # incident closed: its machine and batch
    assert release["read_back"].startswith("Release batch B-217 (255 pieces")


async def test_several_open_incidents_mean_asking() -> None:
    from app.models.incidents import Incident

    tools, _, _ = make_with_incidents()
    repo = tools._incidents._repo
    for n, machine in enumerate(("CNC-3", "CNC-5")):
        await repo.save(
            Incident(
                id=f"INC-{n}",
                machine=machine,
                defect="burr",
                opened_at=datetime(2026, 12, 4, 10, n, tzinfo=UTC),
            )
        )
    unclear = await tools.report_trial_result(10, 0, CTX)
    assert unclear == {"ok": False, "message": "Open incidents on CNC-3, CNC-5. Ask which machine."}


async def test_closing_offers_a_release_only_when_something_was_held() -> None:
    tools, consent, _ = make_with_incidents()
    await reject_45(tools, consent)  # no hold this time
    proposal = await tools.propose_fix("replace bearing", 10, 0, CTX, machine="CNC-3")
    await say_yes(tools, consent, proposal)
    proposal = await tools.report_trial_result(10, 0, CTX, machine="CNC-3")
    closed = await say_yes(tools, consent, proposal)
    assert "nothing to release" in closed["message"]


async def test_one_yes_per_action_from_rejection_to_release() -> None:
    tools, consent, erp = make_with_incidents()
    rejected = await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    hold = rejected["next_proposal"]  # drafted at once: no "hold karun?" question first
    assert hold["read_back"].startswith("Hold") and "reject rate" in rejected["message"]
    assert await erp.machine_status("CNC-3") == MachineStatus.PRODUCTION  # still only a draft

    held = await say_yes(tools, consent, hold)
    assert held["status"] == "committed" and "next_proposal" not in held
    await say_yes(
        tools, consent, await tools.propose_fix("replace bearing", 10, 0, CTX, machine="CNC-3")
    )
    closed = await say_yes(tools, consent, await tools.report_trial_result(10, 0, CTX))
    release = closed["next_proposal"]
    assert release["read_back"].startswith("Release batch B-217 (255 pieces")
    assert "incident is closed" in closed["message"]
    await say_yes(tools, consent, release)
    assert await erp.batch_qty("B-217", "finished") == 255


async def test_no_follow_up_below_the_limit_or_without_a_hold() -> None:
    tools, consent, _ = make_with_incidents()
    small = await say_yes(
        tools, consent, await tools.report_rejection("CNC-3", "B-217", 5, "burr", CTX)
    )
    assert "next_proposal" not in small  # 5 of 300 is under the hold limit
    await say_yes(
        tools, consent, await tools.propose_fix("deburr tool", 10, 0, CTX, machine="CNC-3")
    )
    closed = await say_yes(tools, consent, await tools.report_trial_result(10, 0, CTX))
    assert "next_proposal" not in closed and "nothing to release" in closed["message"]


async def test_undoing_the_trial_result_withdraws_the_drafted_release() -> None:
    tools, consent, erp = make_with_incidents()
    hold = (
        await say_yes(
            tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
        )
    )["next_proposal"]
    await say_yes(tools, consent, hold)
    await say_yes(
        tools, consent, await tools.propose_fix("replace bearing", 10, 0, CTX, machine="CNC-3")
    )
    closed = await say_yes(tools, consent, await tools.report_trial_result(10, 0, CTX))
    release_id = closed["next_proposal"]["action_id"]

    await tools.undo_action(closed["action_id"], CTX)
    await tools._desk.drain()
    release = await tools._desk.get(release_id)
    assert release.status.value == "discarded"  # no release while the fix is unproven
    assert await erp.batch_qty("B-217", "quarantine") == 255

    again = await tools.propose_fix("Replace bearing", 10, 0, CTX, machine="CNC-3")
    assert not again["ok"] and "waiting for its trial result" in again["message"]
    closed = await say_yes(tools, consent, await tools.report_trial_result(10, 0, CTX))
    assert closed["next_proposal"]["action_id"] != release_id  # a fresh draft


async def test_a_release_cannot_be_confirmed_once_the_incident_reopened() -> None:
    import pytest

    from app.actions.desk import ActionError

    tools, consent, _ = make_with_incidents()
    hold = (
        await say_yes(
            tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
        )
    )["next_proposal"]
    await say_yes(tools, consent, hold)
    await say_yes(
        tools, consent, await tools.propose_fix("replace bearing", 10, 0, CTX, machine="CNC-3")
    )
    closed = await say_yes(tools, consent, await tools.report_trial_result(10, 0, CTX))
    incident = await tools._incidents.get(closed["incident"]["id"])
    incident.status = incident.status.__class__.REOPENED
    await tools._incidents._repo.save(incident)
    with pytest.raises(ActionError, match="no longer closed"):
        await tools._desk.confirm(closed["next_proposal"]["action_id"], "supervisor (tap)", "tap")


async def test_an_unclear_yes_returns_the_read_back_to_repeat() -> None:
    tools, consent, _ = make_with_incidents()
    proposal = await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    consent.agent_spoke("s1")
    consent.heard("s1", "this piece")
    reply = await tools.confirm_action(proposal["action_id"], CTX)
    assert not reply["ok"] and reply["read_back"] == proposal["read_back"]
    assert "Read back read_back again" in reply["message"]


async def test_a_trial_drafted_for_an_old_fix_is_withdrawn_when_a_new_fix_is_agreed() -> None:
    """Live run: a trial for "change insert" was confirmed after "spindle bearing" was agreed,
    and the result was recorded against the wrong fix."""
    tools, consent, _ = make_with_incidents()
    hold = (
        await say_yes(
            tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
        )
    )["next_proposal"]
    await say_yes(tools, consent, hold)
    await say_yes(
        tools, consent, await tools.propose_fix("change insert", 10, 0, CTX, machine="CNC-3")
    )
    stale = await tools.report_trial_result(10, 0, CTX)
    await say_yes(
        tools,
        consent,
        await tools.propose_fix("change spindle bearing", 10, 0, CTX, machine="CNC-3"),
    )

    assert (await tools._desk.get(stale["action_id"])).status.value == "discarded"
    fresh = await tools.report_trial_result(10, 0, CTX)
    assert fresh["action_id"] != stale["action_id"]
    assert "after change spindle bearing" in fresh["read_back"]
    closed = await say_yes(tools, consent, fresh)
    incident = await tools._incidents.get(closed["incident"]["id"])
    assert [f.result is not None for f in incident.fixes] == [False, True]


async def test_confirming_a_trial_for_a_superseded_fix_is_refused() -> None:
    import pytest

    from app.actions.desk import ActionError

    tools, consent, _ = make_with_incidents()
    hold = (
        await say_yes(
            tools, consent, await tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
        )
    )["next_proposal"]
    await say_yes(tools, consent, hold)
    await say_yes(
        tools, consent, await tools.propose_fix("change insert", 10, 0, CTX, machine="CNC-3")
    )
    stale = await tools.report_trial_result(10, 0, CTX)
    incident = await tools._incidents.open_for_machine("CNC-3")
    incident.fixes[-1].id = "FX-99"  # another fix became current without the desk knowing
    await tools._incidents._repo.save(incident)
    with pytest.raises(ActionError, match="agreed fix is now"):
        await tools._desk.confirm(stale["action_id"], "supervisor (tap)", "tap")
