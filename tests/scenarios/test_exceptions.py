"""The seven exception cases of the problem statement (§5), as scripted scenarios.

Each test feeds the scripted utterance's tool calls through FloorVox's real tools, desk, policy
and consent checks against the in-memory ERP, and checks the behaviour §5 describes. No model or
network: the model's wording is not tested here, FloorVox's rules are. Step 11 runs the same
cases from recorded audio end to end.
"""

import asyncio
from datetime import UTC, datetime, timedelta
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


class Plant:
    """The demo plant with a clock the scenario can move."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 5, 4, 30, tzinfo=UTC)  # 10:00 plant time
        self.erp = InMemoryErpGateway()
        self.ledger = InMemoryActionLedger()
        self.consent = ConsentTracker()
        incidents = IncidentDesk(InMemoryIncidentRepository(), clock=lambda: self.now)
        self.desk = ActionDesk(
            self.erp,
            self.ledger,
            PolicyEngine(),
            ActionEvents(),
            clock=lambda: self.now,
            incidents=incidents,
        )
        self.tools = PlantToolkit(self.desk, self.erp, self.consent, incidents)
        report = self.tools.report_rejection

        async def spoken_report(machine, batch, quantity, defect, ctx, **kwargs):
            # The supervisor's words reach FloorVox before the agent drafts from them.
            self.consent.heard("s1", f"{machine} {batch} {quantity} piece {defect} reject")
            return await report(machine, batch, quantity, defect, ctx, **kwargs)

        self.tools.report_rejection = spoken_report

    async def yes(self, proposal: dict) -> dict:
        assert proposal["ok"], proposal["message"]
        self.consent.agent_spoke("s1")  # the read-back
        await asyncio.sleep(0.01)
        self.consent.heard("s1", "haan")
        return await self.tools.confirm_action(proposal["action_id"], CTX)

    async def open_drafts(self) -> list:
        return [a for a in await self.ledger.recent(50) if a.status.value == "proposed"]


async def test_1_spoken_correction_replaces_the_draft() -> None:
    """ "40 piece reject… nahi, 45": only the corrected draft can be confirmed."""
    plant = Plant()
    first = await plant.tools.report_rejection("CNC-3", "B-217", 40, "chatter marks", CTX)
    corrected = await plant.tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)

    assert corrected["read_back"] == "CNC-3, batch B-217, 45 pieces rejected, chatter marks."
    assert "Corrected: this replaces the draft for 40 pieces" in corrected["message"]
    assert [a.id for a in await plant.open_drafts()] == [corrected["action_id"]]
    assert (await plant.desk.get(first["action_id"])).status.value == "discarded"

    await plant.yes(corrected)
    assert await plant.erp.batch_qty("B-217", "rejected") == 45  # never 40, never 85


async def test_2_missing_batch_is_asked_with_the_active_batches() -> None:
    """No batch number given: FloorVox asks, offering the batches that have pieces."""
    plant = Plant()
    reply = await plant.tools.report_rejection("CNC-3", "", 45, "chatter marks", CTX)
    assert not reply["ok"]
    assert "Ask for the batch number" in reply["message"] and "B-217" in reply["message"]
    assert await plant.open_drafts() == []


async def test_3_ambiguous_machine_is_asked_never_guessed() -> None:
    """ "Lathe pe problem" with three lathes: FloorVox asks which one."""
    plant = Plant()
    for lathe in ("LATHE-1", "LATHE-2", "LATHE-3"):
        plant.erp.add_machine(lathe)
    reply = await plant.tools.report_rejection("lathe", "B-217", 10, "burr", CTX)
    assert not reply["ok"] and "LATHE-1, LATHE-2, LATHE-3" in reply["message"]
    assert "Ask which one" in reply["message"]
    assert await plant.open_drafts() == []

    named = await plant.tools.report_rejection("lathe 2", "B-217", 10, "burr", CTX)
    assert named["read_back"].startswith("LATHE-2, batch B-217")


async def test_4_duplicate_report_within_30_minutes_asks_first() -> None:
    """The same machine and batch again within 30 minutes: "Already logged… add or new?"."""
    plant = Plant()
    first = await plant.yes(
        await plant.tools.report_rejection("CNC-3", "B-217", 10, "chatter marks", CTX)
    )
    plant.now += timedelta(minutes=12)
    again = await plant.tools.report_rejection("CNC-3", "B-217", 10, "chatter marks", CTX)
    assert not again["ok"]
    assert f"Already logged as {first['action_id']} at 10:00" in again["message"]
    assert await plant.open_drafts() == []

    added = await plant.tools.report_rejection(
        "CNC-3", "B-217", 10, "chatter marks", CTX, new_report=True
    )
    assert added["ok"]  # the supervisor said these are new pieces

    plant.now += timedelta(minutes=31)
    later = await plant.tools.report_rejection("CNC-3", "B-217", 5, "burr", CTX)
    assert later["ok"]  # outside the window: an ordinary new report


async def test_5_low_confidence_batch_is_re_asked_digit_by_digit() -> None:
    """ "B-2l7" heard over grinder noise: validation fails, nothing is committed."""
    plant = Plant()
    reply = await plant.tools.report_rejection("CNC-3", "B-2l7", 45, "chatter marks", CTX)
    assert not reply["ok"] and "digit by digit" in reply["message"]
    assert await plant.open_drafts() == []
    assert await plant.erp.batch_qty("B-217", "rejected") == 0

    spoken = await plant.tools.report_rejection("cnc 3", "b 217", 45, "chatter marks", CTX)
    assert spoken["read_back"].startswith("CNC-3, batch B-217")  # spacing and case only


async def test_6_out_of_policy_release_and_purchase() -> None:
    """ "Hold hatao, machine chalu karo" with the hold open; a purchase above the limit."""
    plant = Plant()
    rejected = await plant.yes(
        await plant.tools.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
    )
    await plant.yes(rejected["next_proposal"])  # the hold
    refused = await plant.tools.propose_release(CTX, machine="CNC-3", batch="B-217")
    assert not refused["ok"]
    assert "SOP-QA-03 §5" in refused["message"] and "escalate" in refused["message"]
    assert await plant.erp.machine_status("CNC-3") == MachineStatus.PROBLEM

    purchase = await plant.tools.request_spare_part("spindle bearing", 2, "worn", CTX)
    assert purchase["needs_plant_lead_approval"] is True  # 2 x ₹18,400 is above ₹5,000
    waiting = await plant.yes(purchase)
    assert waiting["status"] == "needs_approval"


async def test_7_undo_within_the_window_and_not_after() -> None:
    """ "Pichla wala cancel karo": a compensating transaction within the undo window."""
    plant = Plant()
    done = await plant.yes(await plant.tools.report_rejection("CNC-3", "B-217", 5, "burr", CTX))
    started = await plant.tools.undo_action(done["action_id"], CTX)
    assert started["ok"] and started["status"] == "undoing"
    await plant.desk.drain()
    assert (await plant.desk.get(done["action_id"])).status.value == "undone"
    assert await plant.erp.batch_qty("B-217", "rejected") == 0

    late = await plant.yes(await plant.tools.report_rejection("CNC-3", "B-217", 5, "burr", CTX))
    plant.now += timedelta(minutes=3)  # the window is 120 s
    refused = await plant.tools.undo_action(late["action_id"], CTX)
    assert not refused["ok"] and "undo window" in refused["message"]
    assert await plant.erp.batch_qty("B-217", "rejected") == 5


async def test_5b_batch_digits_without_the_prefix() -> None:
    """ "Batch do ek saat" (2-1-7): the plant's B- prefix is implied when only one batch fits."""
    plant = Plant()
    spoken = await plant.tools.report_rejection("CNC-3", "2-1-7", 45, "chatter marks", CTX)
    assert spoken["read_back"].startswith("CNC-3, batch B-217")
    wrong = await plant.tools.report_rejection("CNC-3", "2-7-1", 45, "chatter marks", CTX)
    assert not wrong["ok"] and "digit by digit" in wrong["message"]


async def test_4b_no_duplicate_question_after_the_incident_is_closed() -> None:
    """Live run: the 10:52 incident was fixed and released at 11:03, and a new report at 11:18
    was still asked "wahi ya naye?". After a verified fix it is a new problem."""
    plant = Plant()
    t = plant.tools
    rejected = await plant.yes(await t.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX))
    await plant.yes(rejected["next_proposal"])
    await plant.yes(await t.propose_fix("replace spindle bearing", 10, 0, CTX, machine="CNC-3"))
    closed = await plant.yes(await t.report_trial_result(10, 0, CTX))
    await plant.yes(closed["next_proposal"])

    plant.now += timedelta(minutes=10)
    again = await t.report_rejection("CNC-3", "B-217", 10, "chatter marks", CTX)
    assert again["ok"], again["message"]


async def test_1b_other_trial_numbers_correct_the_fix_draft() -> None:
    """Live run: the fix was read back with 10 trial pieces, the supervisor said "15 piece
    try kare", and the 10-piece draft was read back again and agreed."""
    plant = Plant()
    t = plant.tools
    rejected = await plant.yes(await t.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX))
    await plant.yes(rejected["next_proposal"])
    ten = await t.propose_fix("change spindle bearing", 10, 0, CTX, machine="CNC-3")

    early = await t.report_trial_result(15, 0, CTX)  # said before the fix was agreed
    assert not early["ok"] and "not agreed yet" in early["message"]

    fifteen = await t.propose_fix("change spindle bearing", 15, 0, CTX, machine="CNC-3")
    assert "15 trial pieces" in fifteen["read_back"] and "Corrected" in fifteen["message"]
    assert (await plant.desk.get(ten["action_id"])).status.value == "discarded"
    same = await t.propose_fix("change spindle bearing", 15, 0, CTX, machine="CNC-3")
    assert same["action_id"] == fifteen["action_id"]  # a repeat is the same draft

    await plant.yes(fifteen)
    trial = await t.report_trial_result(15, 0, CTX)
    assert "0 of 15" in trial["read_back"]


async def test_6b_trial_below_the_plant_minimum_or_unfinished() -> None:
    """ "5 piece trial" is below SOP-QA-11's minimum; "5 mein se 0" against an agreed 10 is an
    unfinished trial, not a failed fix."""
    plant = Plant()
    t = plant.tools
    rejected = await plant.yes(await t.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX))
    await plant.yes(rejected["next_proposal"])

    small = await t.propose_fix("change spindle bearing", 5, 0, CTX, machine="CNC-3")
    assert (
        not small["ok"] and "SOP-QA-11 §2" in small["message"] and "at least 10" in small["message"]
    )
    assert await plant.open_drafts() == []

    await plant.yes(await t.propose_fix("change spindle bearing", 10, 0, CTX, machine="CNC-3"))
    short = await t.report_trial_result(5, 0, CTX)
    assert not short["ok"] and "run the other 5" in short["message"]
    incident = await plant.tools._incidents.open_for_machine("CNC-3")
    assert incident.reopen_count == 0 and incident.current_fix.result is None

    failed_early = await t.report_trial_result(5, 2, CTX)  # 2 bad of 5 already misses 0 allowed
    assert failed_early["ok"] and "2 of 5" in failed_early["read_back"]


async def test_8_a_defect_the_supervisor_did_not_say_is_not_drafted() -> None:
    """Evaluation, 6 Dec: the defect was not heard, and the agent drafted one anyway."""
    plant = Plant()
    plant.consent.heard("s1", "CNC-3 ma B-217 batch na vees piece ne lidhe reject thaya")
    reply = await PlantToolkit.report_rejection(
        plant.tools, "CNC-3", "B-217", 20, "chatter marks", CTX
    )
    assert not reply["ok"] and "did not say" in reply["message"]
    assert await plant.open_drafts() == []

    plant.consent.heard("s1", "taper ને લીધે")  # the supervisor answers the question
    answered = await PlantToolkit.report_rejection(plant.tools, "CNC-3", "B-217", 20, "taper", CTX)
    assert answered["ok"]
