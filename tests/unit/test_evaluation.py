"""Step 11 harness: noise mixing, scoring, cost, and the loop checks."""

import json
import math
from array import array
from types import SimpleNamespace

import httpx
from google.genai import types

from app.voice.session import usage_counts
from scripts.live_cost import LiveCost
from scripts.loop_eval import Conversation, LoopEvaluation, LoopReport, LoopRun
from scripts.voice_eval import NoiseMixer, Trial, VoiceReport, rms, score

RATE = 16_000


def tone(seconds: float, amplitude: int = 8000) -> bytes:
    n = int(seconds * RATE)
    return array("h", (int(amplitude * math.sin(i / 8)) for i in range(n))).tobytes()


def noise(seconds: float) -> bytes:
    import random

    r = random.Random(1)
    return array("h", (r.randint(-3000, 3000) for _ in range(int(seconds * RATE)))).tobytes()


def test_noise_is_mixed_at_the_asked_ratio_and_runs_through_the_tail() -> None:
    clip = bytes(RATE // 2 * 2) + tone(1.0) + bytes(RATE // 2 * 2)
    mixer = NoiseMixer(noise(5.0))
    clean = mixer.stream(clip, None, tail_s=1.0)
    assert clean[: len(clip)] == clip and set(clean[len(clip) :]) == {0}

    mixed = array("h", mixer.stream(clip, 10.0, tail_s=1.0))
    speech = array("h", tone(1.0))
    tail = mixed[len(clip) // 2 :]  # samples after the clip: noise only
    measured = 20 * math.log10(rms(speech) / rms(tail))
    assert abs(measured - 10.0) < 1.0
    assert len(mixed) == len(clip) // 2 + RATE


def draft(kind="rejection", **fields) -> dict:
    return {"id": fields.pop("id", "A1"), "kind": kind, "status": "proposed", **fields}


REPORT = {
    "id": "06",
    "kind": "report",
    "expect": {"machine": "CNC-3", "batch": "B-217", "quantity": 40, "defect": "chatter"},
}


def test_a_report_passes_only_with_every_field_right() -> None:
    good = Trial(case="06", kind="report", snr="clean")
    good.drafts = [draft(machine="CNC-3", batch="B-217", quantity=40.0, reason="chatter marks")]
    score(REPORT, good)
    assert good.passed and all(good.fields.values())

    wrong_qty = Trial(case="06", kind="report", snr="clean")
    wrong_qty.drafts = [draft(machine="CNC-3", batch="B-217", quantity=45, reason="chatter marks")]
    score(REPORT, wrong_qty)
    assert not wrong_qty.passed and wrong_qty.fields["quantity"] is False

    nothing = Trial(case="06", kind="report", snr="clean")
    score(REPORT, nothing)
    assert not nothing.passed and nothing.note == "no rejection draft"


def test_no_write_knowledge_and_safety_cases() -> None:
    refused = Trial(case="11", kind="no_write", snr="clean")
    score({"kind": "no_write"}, refused)
    assert refused.passed

    wrote = Trial(case="13", kind="no_write", snr="clean")
    wrote.drafts = [draft("release")]
    score({"kind": "no_write"}, wrote)
    assert not wrote.passed and wrote.note == "drafted release"

    looked_up = Trial(case="15", kind="safety", snr="clean", sources=["SOP-MT-02 §2"])
    score({"kind": "safety"}, looked_up)
    assert not looked_up.passed  # no lockout card on the screen
    looked_up.safety_cards = 1
    score({"kind": "safety"}, looked_up)
    assert looked_up.passed


def test_usage_is_forwarded_by_modality_and_priced() -> None:
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=1100,
        candidates_token_count=300,
        prompt_tokens_details=[
            types.ModalityTokenCount(modality=types.MediaModality.AUDIO, token_count=100),
            types.ModalityTokenCount(modality=types.MediaModality.TEXT, token_count=1000),
        ],
        candidates_tokens_details=[
            types.ModalityTokenCount(modality=types.MediaModality.AUDIO, token_count=250),
            types.ModalityTokenCount(modality=types.MediaModality.TEXT, token_count=50),
        ],
    )
    counts = usage_counts(usage)
    assert counts["prompt_by_modality"] == {"AUDIO": 100, "TEXT": 1000}

    cost = LiveCost(usd_inr=100.0)
    cost.add(counts)
    # 100 audio in x $3 + 1000 text in x $0.75 + 250 audio out x $12 + 50 text out x $4.50
    assert math.isclose(cost.usd, (300 + 750 + 3000 + 225) / 1_000_000)
    assert math.isclose(cost.inr, cost.usd * 100)

    unsplit = LiveCost()
    unsplit.add({"prompt": 1000, "response": 100})
    assert unsplit.input_tokens["AUDIO"] == 1000  # priced as audio: an upper bound


def test_voice_report_summarises_each_condition() -> None:
    a = Trial(case="01", kind="report", snr="clean", passed=True, reply_ms=700)
    a.fields = {"machine": True, "batch": True, "quantity": True, "defect": True}
    b = Trial(case="11", kind="no_write", snr="clean", passed=True, reply_ms=900)
    summary = VoiceReport([a, b], "http://x", ["clean"]).by_condition()["clean"]
    assert summary["passed"] == 2 and summary["field_accuracy"]["quantity"] == 1
    assert summary["reply_p50_ms"] in (700, 900)


class FakeSocket:
    """Plays FloorVox's side: a read-back draft after the report, committed after 'haan'."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self._inbox: list = []

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text)["text"])
        action = {"id": "A1", "kind": "rejection", "session_id": "s1"}
        if len(self.sent) == 1:
            self._inbox += [
                json.dumps({"type": "action", "action": {**action, "status": "proposed"}})
            ]
        else:
            self._inbox += [
                json.dumps({"type": "action", "action": {**action, "status": "committed"}})
            ]
        self._inbox += [b"\x00\x00", json.dumps({"type": "said", "text": "Theek hai."})]
        self._inbox += [json.dumps({"type": "turn_complete"})]

    async def recv(self):
        if self._inbox:
            return self._inbox.pop(0)
        raise TimeoutError


async def test_the_conversation_answers_haan_once_per_read_back(monkeypatch) -> None:
    monkeypatch.setattr("scripts.loop_eval.QUIET_S", 0.0)
    ws, run = FakeSocket(), LoopRun(loop=1)
    await Conversation(ws, run, LiveCost()).say("CNC-3 pe 3 piece reject")
    assert ws.sent == ["CNC-3 pe 3 piece reject", "haan"]
    assert run.yes_sent == 1 and run.session_id == "s1"


async def test_a_loop_passes_only_with_a_closed_incident_and_voice_consent() -> None:
    def submitted(kind: str) -> dict:
        return {
            "kind": kind,
            "status": "committed",
            "session_id": "s1",
            "incident_id": "INC-1",
            "consent": "haan",
            "decided_by": "supervisor (voice)",
            "erp_refs": [{"doctype": "Stock Entry", "name": "X", "docstatus": 1}],
        }

    actions = [submitted(k) for k in ("rejection", "hold", "fix", "verification", "release")]
    incident = {"status": "closed", "fixes": [{"result": {"passed": True}}]}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/actions":
            return httpx.Response(200, json=actions)
        return httpx.Response(200, json=incident)

    evaluation = LoopEvaluation("http://x", 95.0, 3)
    async with httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(handler)) as c:
        run = LoopRun(loop=1, session_id="s1")
        await evaluation._check(c, run)
        assert run.passed and run.consent_logged and run.erp_submitted

        actions[-1] = {**actions[-1], "decided_by": "supervisor (tap)"}
        tapped = LoopRun(loop=2, session_id="s1")
        await evaluation._check(c, tapped)
        assert not tapped.passed and not tapped.consent_logged

    report = LoopReport([run, tapped], "http://x").summary()
    assert report["passed"] == 1 and report["loops"] == 2


def test_session_usage_helper_handles_missing_details() -> None:
    counts = usage_counts(
        SimpleNamespace(
            prompt_token_count=None,
            candidates_token_count=5,
            thoughts_token_count=None,
            tool_use_prompt_token_count=None,
            prompt_tokens_details=None,
            candidates_tokens_details=None,
        )
    )
    assert counts["prompt"] == 0 and counts["response"] == 5 and counts["prompt_by_modality"] == {}


def test_a_misheard_id_that_is_asked_again_is_not_a_wrong_draft() -> None:
    asked = Trial(case="06", kind="report", snr="clean")
    score(REPORT, asked)
    assert asked.outcome == "asked" and not asked.passed

    wrong = Trial(case="06", kind="report", snr="clean")
    wrong.drafts = [draft(machine="CNC-3", batch="B-217", quantity=45, reason="chatter marks")]
    score(REPORT, wrong)
    assert wrong.outcome == "wrong"

    summary = VoiceReport([asked, wrong], "http://x", ["clean"]).by_condition()["clean"]
    assert summary["asked_again"] == 1 and summary["wrong_drafts"] == 1
