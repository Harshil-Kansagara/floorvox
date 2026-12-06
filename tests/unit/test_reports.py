import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.models.reports import ShiftTexts
from app.policy.consent import ConsentTracker
from app.policy.engine import PolicyEngine
from app.reports.figures import PlantFigures, current_shift
from app.reports.shift_summary import (
    ShiftSummaryService,
    ShiftWriter,
    TemplateShiftWriter,
    numbers_not_in,
)
from app.tools.plant_toolkit import PlantToolkit
from app.tools.report_toolkit import ReportToolkit

CTX = SimpleNamespace(session=SimpleNamespace(id="s1"))
NOON = datetime(2026, 12, 5, 6, 30, tzinfo=UTC)  # 12:00 plant time, shift A


class Plant:
    def __init__(self) -> None:
        self.now = NOON
        self.ledger = InMemoryActionLedger()
        self.consent = ConsentTracker()
        self.incidents = IncidentDesk(InMemoryIncidentRepository(), clock=lambda: self.now)
        erp = InMemoryErpGateway()
        desk = ActionDesk(
            erp, self.ledger, PolicyEngine(), ActionEvents(), lambda: self.now, self.incidents
        )
        self.tools = PlantToolkit(desk, erp, self.consent, self.incidents)
        self.figures = PlantFigures(self.ledger, self.incidents)

    async def yes(self, proposal: dict) -> dict:
        assert proposal["ok"], proposal["message"]
        self.consent.agent_spoke("s1")
        await asyncio.sleep(0.01)
        self.consent.heard("s1", "haan")
        return await self.tools.confirm_action(proposal["action_id"], CTX)

    async def closed_loop(self, first_fix_fails: bool) -> None:
        t = self.tools
        rejected = await self.yes(
            await t.report_rejection("CNC-3", "B-217", 45, "chatter marks", CTX)
        )
        await self.yes(rejected["next_proposal"])
        self.now += timedelta(minutes=20)
        if first_fix_fails:
            await self.yes(await t.propose_fix("reduce cutting load", 10, 0, CTX, machine="CNC-3"))
            await self.yes(await t.report_trial_result(10, 3, CTX))
        await self.yes(await t.propose_fix("replace spindle bearing", 10, 0, CTX, machine="CNC-3"))
        self.now += timedelta(minutes=20)
        closed = await self.yes(await t.report_trial_result(10, 0, CTX))
        await self.yes(closed["next_proposal"])


def test_shifts_follow_the_plant_clock() -> None:
    assert current_shift(NOON)[0] == "A (06:00-14:30)"
    night = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)  # 01:30 on 6 Dec, plant time
    name, start, end = current_shift(night)
    assert name == "C (23:00-06:00)" and start.day == 5 and end.day == 6


async def test_shift_figures_are_counted_from_the_log() -> None:
    plant = Plant()
    await plant.closed_loop(first_fix_fails=True)
    f = await plant.figures.shift(plant.now)
    assert f.rejected_pieces == 45 and f.rejections[0].defect == "chatter marks"
    assert (f.holds, f.pieces_held, f.releases) == (1, 255, 1)
    assert (f.incidents_opened, f.incidents_closed, f.fixes_failed) == (1, 1, 1)
    assert f.fixes_verified == ["replace spindle bearing (CNC-3)"] and f.still_open == []

    later = await plant.figures.shift(plant.now + timedelta(hours=9))
    assert later.rejected_pieces == 0  # the next shift starts empty


async def test_outcomes_for_the_console() -> None:
    plant = Plant()
    await plant.closed_loop(first_fix_fails=True)
    o = await plant.figures.outcomes(plant.now)
    assert (o.incidents_closed, o.incidents_open, o.reopened) == (1, 0, 1)
    assert o.first_time_fix_rate == 0.0 and o.median_minutes_to_close == 40.0
    assert o.pieces_contained == 255

    second = Plant()
    await second.closed_loop(first_fix_fails=False)
    assert (await second.figures.outcomes(second.now)).first_time_fix_rate == 1.0


class FakeWriter(ShiftWriter):
    def __init__(self, texts: ShiftTexts) -> None:
        self.texts = texts

    async def write(self, figures):
        return self.texts


async def test_gemini_text_is_used_only_when_its_numbers_check_out() -> None:
    plant = Plant()
    await plant.closed_loop(first_fix_fails=False)
    good = ShiftTexts(
        english="45 pieces rejected for chatter marks; INC closed after a new spindle bearing.",
        gujarati="૪૫ પીસ chatter marks માટે રિજેક્ટ; બેરિંગ બદલ્યા પછી ઇન્સિડન્ટ બંધ.",
    )
    summary = await ShiftSummaryService(
        plant.figures, FakeWriter(good), lambda: plant.now
    ).summary()
    assert summary.written_by == "gemini" and summary.english == good.english

    made_up = ShiftTexts(english="47 pieces rejected.", gujarati="૪૫ પીસ રિજેક્ટ.")
    summary = await ShiftSummaryService(
        plant.figures, FakeWriter(made_up), lambda: plant.now
    ).summary()
    assert summary.written_by == "template" and "45 pieces rejected" in summary.english
    assert "47" not in summary.english


def test_numbers_are_checked_in_gujarati_digits_too() -> None:
    from app.models.reports import ShiftFigures

    f = ShiftFigures(shift="A", start=NOON, end=NOON, rejected_pieces=45)
    assert numbers_not_in(f, "૪૫ પીસ") == []
    assert numbers_not_in(f, "૫૦ પીસ") == ["50"]


async def test_voice_tool_gives_both_languages() -> None:
    plant = Plant()
    await plant.closed_loop(first_fix_fails=False)
    service = ShiftSummaryService(plant.figures, TemplateShiftWriter(), lambda: plant.now)
    reply = await ReportToolkit(service).shift_summary()
    assert reply["shift"] == "A (06:00-14:30)"
    assert "45 pieces rejected" in reply["english"] and "45 પીસ રિજેક્ટ" in reply["gujarati"]


def test_reports_api_for_the_console() -> None:
    from fastapi.testclient import TestClient

    from app.core.application import FloorVoxApplication
    from app.core.config import Settings

    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"),
        erp=InMemoryErpGateway(),
        ledger=InMemoryActionLedger(),
        incident_repository=InMemoryIncidentRepository(),
    )
    client = TestClient(app.build())
    summary = client.post("/api/reports/shift").json()
    assert summary["written_by"] == "template" and "0 pieces rejected" in summary["english"]
    outcomes = client.get("/api/reports/outcomes").json()
    assert outcomes["incidents_closed"] == 0 and outcomes["first_time_fix_rate"] is None
    assert client.get("/api/reports/current-shift").json()["name"] in "ABC"


def test_plant_timezone_is_a_setting_not_the_servers() -> None:
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    berlin = Settings(_env_file=None, plant_timezone="Europe/Berlin").plant_tz
    assert current_shift(NOON, berlin)[0] == "A (06:00-14:30)"  # 07:30 in Berlin
    assert current_shift(datetime(2026, 12, 5, 4, 0, tzinfo=UTC), berlin)[0].startswith("C")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, plant_timezone="Asia/Kolkatta")


class CountingWriter(ShiftWriter):
    def __init__(self) -> None:
        self.calls = 0

    async def write(self, figures):
        self.calls += 1
        return ShiftTexts(english="45 pieces rejected so far.", gujarati="૪૫ પીસ રિજેક્ટ.")


async def test_voice_gets_the_template_at_once_and_the_console_text_is_kept() -> None:
    plant = Plant()
    await plant.closed_loop(first_fix_fails=False)
    writer = CountingWriter()
    service = ShiftSummaryService(plant.figures, writer, lambda: plant.now)

    spoken = await ReportToolkit(service).shift_summary()
    assert writer.calls == 0 and "so far" in spoken["english"]  # no second model call

    first = await service.summary()
    again = await service.summary()
    assert writer.calls == 1 and again == first  # same figures: Gemini is not asked twice

    figures = await plant.figures.shift(plant.now)
    assert '"rejected_pieces":45,' in figures.model_dump_json()  # 45, never 45.0
