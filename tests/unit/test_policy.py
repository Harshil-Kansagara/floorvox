import pytest

from app.models.policy import PlantRules
from app.policy.consent import ConsentTracker, classify
from app.policy.engine import PolicyEngine


def test_rejection_above_available_stock_is_refused() -> None:
    result = PolicyEngine().check_rejection(500, "B-217", available=300, batch_total=300)
    assert not result.allowed and "only 300" in result.message


def test_rejection_rate_above_limit_suggests_hold() -> None:
    result = PolicyEngine().check_rejection(45, "B-217", available=300, batch_total=300)
    assert result.allowed and result.suggest_hold
    assert "15% (45 of 300)" in result.notes[0]


def test_small_rejection_needs_no_hold() -> None:
    result = PolicyEngine().check_rejection(9, "B-217", available=300, batch_total=300)
    assert result.allowed and not result.suggest_hold


@pytest.mark.parametrize("qty", [0, -3, 2.5])
def test_rejection_quantity_must_be_positive_whole(qty: float) -> None:
    assert not PolicyEngine().check_rejection(qty, "B-217", 300, 300).allowed


def test_purchase_above_limit_needs_approval() -> None:
    engine = PolicyEngine(PlantRules(purchase_approval_limit_inr=5_000))
    assert engine.check_purchase(1, 18_400, in_stock=0).requires_approval
    assert not engine.check_purchase(2, 840, in_stock=0).requires_approval


@pytest.mark.parametrize(
    ("text", "verdict"),
    [
        ("haan", True),
        ("Haan, sahi hai", True),
        ("હા બરાબર છે", True),
        ("हाँ जी", True),
        ("nahi, 45", False),
        ("haan nahi", False),  # mixed: never treated as a yes
        ("ના", False),
        ("CNC-3 pe 45 reject", None),
        ("", None),
    ],
)
def test_classify_answers(text: str, verdict: bool | None) -> None:
    assert classify(text) is verdict


class Clock:
    def __init__(self) -> None:
        from datetime import UTC, datetime

        self.now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def tick(self, seconds: float = 1.0) -> None:
        from datetime import timedelta

        self.now += timedelta(seconds=seconds)


def test_hindi_full_stop_does_not_hide_the_yes() -> None:
    assert classify("हां।") is True
    assert classify("नहीं।") is False


def test_answer_ignores_the_late_report_transcript() -> None:
    clock = Clock()
    tracker = ConsentTracker(clock)
    proposed_at = clock()
    clock.tick()
    tracker.heard("s1", "CNC-3 pe 40 piece reject... nahi, 45")  # report, arriving late
    clock.tick()
    tracker.agent_spoke("s1")  # read-back
    clock.tick()
    tracker.heard("s1", "Haan, sahi hai.")
    assert classify(tracker.answer("s1", proposed_at)) is True


def test_a_second_answer_replaces_an_unclear_first_one() -> None:
    clock = Clock()
    tracker = ConsentTracker(clock)
    proposed_at = clock()
    tracker.agent_spoke("s1")
    clock.tick()
    tracker.heard("s1", "theek hai na")
    assert classify(tracker.answer("s1", proposed_at)) is False
    clock.tick()
    tracker.agent_spoke("s1")  # FloorVox asks again
    clock.tick()
    tracker.heard("s1", "haan")
    assert tracker.answer("s1", proposed_at) == "haan"


def test_words_after_the_yes_do_not_hide_it() -> None:
    clock = Clock()
    tracker = ConsentTracker(clock)
    proposed_at = clock()
    tracker.agent_spoke("s1")
    clock.tick()
    tracker.heard("s1", "haan")
    clock.tick()
    tracker.agent_spoke("s1")  # FloorVox says "theek hai" before calling the tool
    assert tracker.answer("s1", proposed_at) == "haan"


async def test_consent_waits_briefly_for_late_transcript() -> None:
    import asyncio
    from datetime import UTC, datetime

    tracker = ConsentTracker()
    proposed_at = datetime.now(UTC)

    async def late_haan() -> None:
        await asyncio.sleep(0.2)
        tracker.heard("s1", "haan")

    task = asyncio.create_task(late_haan())
    verdict, text = await tracker.wait_for_answer("s1", proposed_at, timeout_s=1.0)
    assert verdict is True and text == "haan"
    await task


def test_plant_rules_come_from_settings() -> None:
    from fastapi.testclient import TestClient

    from app.core.application import FloorVoxApplication
    from app.core.config import Settings

    settings = Settings(
        _env_file=None,
        app_env="test",
        plant_reject_rate_limit=0.2,
        plant_approval_limit_inr=25_000,
        plant_undo_window_s=300,
        plant_min_trial_pieces=20,
    )
    engine = PolicyEngine(settings.plant_rules)
    assert not engine.check_rejection(45, "B-217", 300, 300).suggest_hold  # 15% < 20%
    assert not engine.check_purchase(1, 18_400, 0).requires_approval
    app = FloorVoxApplication(settings)
    rules = TestClient(app.build()).get("/api/plant/rules").json()
    assert rules == {
        "reject_rate_hold_threshold": 0.2,
        "purchase_approval_limit_inr": 25_000,
        "undo_window_s": 300,
        "min_trial_pieces": 20,
    }


def test_impossible_rules_are_refused() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None, plant_reject_rate_limit=1.5)
