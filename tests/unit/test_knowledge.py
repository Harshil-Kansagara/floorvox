"""Plant knowledge: corpus, search backends, cited diagnosis and the agent tools."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.core.application import FloorVoxApplication
from app.core.config import Settings
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.diagnosis import CauseRanker, DiagnosisService, GeminiCauseRanker
from app.knowledge.log import KnowledgeLog
from app.knowledge.search import AgentSearchKnowledgeSearch, InMemoryKnowledgeSearch
from app.models.knowledge import Confidence, LikelyCause, PassageKind, RankedCauses
from app.policy.engine import PolicyEngine
from app.tools.knowledge_toolkit import KnowledgeToolkit
from scripts.knowledge_eval import evaluate, matches

CORPUS = KnowledgeCorpus.from_folder()
QUESTIONS = Path(__file__).resolve().parents[2] / "eval" / "knowledge_questions.json"


# Corpus


def test_every_sop_section_and_past_fix_is_a_citable_passage() -> None:
    chatter = CORPUS.get("SOP-QA-07 §7")
    assert chatter.heading == "Cause 5: spindle bearing play" and chatter.kind == PassageKind.SOP
    assert "SOP-MT-12" in chatter.text
    fix = CORPUS.get("PF-2026-044")
    assert fix.kind == PassageKind.PAST_FIX and fix.machine == "CNC-3"
    assert "spindle bearings replaced" in fix.text
    assert CORPUS.get("pf-2026-044") is fix  # found by its Agent Search document ID too
    assert all("§" in p.id or p.kind == PassageKind.PAST_FIX for p in CORPUS.passages)


def test_safety_steps_are_marked_and_lockout_is_pulled_in_when_referenced() -> None:
    lockout = CORPUS.get("SOP-MT-02 §2")
    assert lockout.safety and lockout.heading == "Lockout steps"
    steps = CORPUS.safety_steps({"SOP-MT-12"})
    ids = [p.id for p in steps]
    assert "SOP-MT-12 §2" in ids and "SOP-MT-02 §2" in ids  # SOP-MT-12 says "as per SOP-MT-02"
    assert lockout.text.startswith("1. Tell the operator and the supervisor")


# Search


async def test_in_memory_search_meets_the_eval_set() -> None:
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
    report = await evaluate(InMemoryKnowledgeSearch(CORPUS), questions)
    assert report["hit_at_3"] == 1.0, [r for r in report["rows"] if r["rank"] is None]


async def test_search_can_be_limited_to_past_fixes() -> None:
    hits = await InMemoryKnowledgeSearch(CORPUS).search(
        "chatter marks CNC-3", 5, PassageKind.PAST_FIX
    )
    assert hits and all(h.passage.kind == PassageKind.PAST_FIX for h in hits)


def test_eval_matching_by_document_or_section() -> None:
    assert matches("SOP-QA-07", "SOP-QA-07 §3") and matches("SOP-QA-07 §3", "SOP-QA-07 §3")
    assert not matches("SOP-QA-07 §3", "SOP-QA-07 §4")


class FakePager:
    def __init__(self, ids: list[str]) -> None:
        self._ids = ids

    def __aiter__(self):
        async def gen():
            for i in self._ids:
                yield SimpleNamespace(id=i, document=SimpleNamespace(id=i))

        return gen()


class FakeSearchClient:
    def __init__(self, ids: list[str]) -> None:
        self.ids, self.requests = ids, []

    async def search(self, request):
        self.requests.append(request)
        return FakePager(self.ids)


async def test_agent_search_maps_results_back_to_local_passages() -> None:
    client = FakeSearchClient(["sop-qa-07-s7", "retired-doc", "pf-2026-044", "sop-qa-07-s3"])
    search = AgentSearchKnowledgeSearch(CORPUS, client, "projects/p/.../default_search")
    hits = await search.search("chatter keeps coming back", 2)
    assert [h.passage.id for h in hits] == ["SOP-QA-07 §7", "PF-2026-044"]  # unknown ID skipped
    assert client.requests[0].query == "chatter keeps coming back"
    only_fixes = await search.search("chatter", 3, PassageKind.PAST_FIX)
    assert [h.passage.id for h in only_fixes] == ["PF-2026-044"]


# Diagnosis


class FakeRanker(CauseRanker):
    def __init__(self, causes: list[LikelyCause] | None = None, fail: bool = False) -> None:
        self.causes, self.fail, self.calls = causes or [], fail, []

    async def rank(self, machine, defect, tried, sources):
        self.calls.append({"tried": tried, "sources": [p.id for p in sources]})
        if self.fail:
            raise TimeoutError("model timed out")
        return self.causes


def cause(name: str, *cites: str, confidence: Confidence = Confidence.MEDIUM) -> LikelyCause:
    return LikelyCause(cause=name, confidence=confidence, why="because", citations=list(cites))


async def reopened_incident():
    erp = InMemoryErpGateway()
    incidents = IncidentDesk(InMemoryIncidentRepository())
    desk = ActionDesk(
        erp, InMemoryActionLedger(), PolicyEngine(), ActionEvents(), incidents=incidents
    )
    for proposal in (await desk.propose_rejection("s", "CNC-3", "B-217", 45, "chatter marks"),):
        await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")
    fix = await desk.propose_fix("s", "CNC-3", "reduce cutting load", 10, 0, "")
    await desk.confirm(fix.action.id, "supervisor (voice)", "haan")
    trial = await desk.propose_verification("s", "CNC-3", 10, 3)
    await desk.confirm(trial.action.id, "supervisor (voice)", "haan")
    return incidents


async def test_diagnosis_keeps_only_cited_causes_and_quotes_safety_from_the_sop() -> None:
    incidents = await reopened_incident()
    ranker = FakeRanker(
        [
            cause(
                "spindle bearing play", "SOP-QA-07 §7", "PF-2026-044", confidence=Confidence.HIGH
            ),
            cause("machine needs a reboot"),  # no citation: dropped
            cause("made-up cause", "SOP-XX-99 §1"),  # citation not given to the model: dropped
            cause("worn insert", "SOP-QA-07 §3"),
            cause("third cause", "SOP-QA-07 §4"),  # beyond two
        ]
    )
    result = await DiagnosisService(
        InMemoryKnowledgeSearch(CORPUS), CORPUS, incidents, ranker
    ).diagnose("CNC-3")

    assert [c.cause for c in result.causes] == ["spindle bearing play", "worn insert"]
    assert "PF-2026-044" in ranker.calls[0]["sources"]  # the past fix that matches the story
    assert result.already_tried == ["reduce cutting load (3 of 10 still defective)"]
    assert ranker.calls[0]["tried"] == result.already_tried
    assert "SOP-QA-07 §7" in ranker.calls[0]["sources"]
    assert not any(CORPUS.get(s).safety for s in ranker.calls[0]["sources"])
    safety = {p.id: p.text for p in result.safety_steps}
    assert safety["SOP-QA-07 §2"] == CORPUS.get("SOP-QA-07 §2").text  # word for word
    assert "SOP-MT-02 §2" in safety  # SOP-QA-07 §2 calls for lockout
    assert {p.id for p in result.sources} == {"SOP-QA-07 §7", "PF-2026-044", "SOP-QA-07 §3"}


async def test_diagnosis_without_a_model_answer_still_offers_sources() -> None:
    incidents = await reopened_incident()
    result = await DiagnosisService(
        InMemoryKnowledgeSearch(CORPUS), CORPUS, incidents, FakeRanker(fail=True)
    ).diagnose("CNC-3")
    assert result.causes == [] and result.sources and "did not answer" in result.note


async def test_diagnosis_needs_an_open_incident() -> None:
    incidents = IncidentDesk(InMemoryIncidentRepository())
    result = await DiagnosisService(
        InMemoryKnowledgeSearch(CORPUS), CORPUS, incidents, FakeRanker()
    ).diagnose("CNC-3")
    assert result.note == "There is no open incident on CNC-3."


class FakeModels:
    def __init__(self) -> None:
        self.calls = []

    async def generate_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        parsed = RankedCauses(causes=[cause("spindle bearing play", "SOP-QA-07 §7")])
        return SimpleNamespace(parsed=parsed, text=None)


async def test_gemini_ranker_asks_for_structured_causes_from_the_given_sources() -> None:
    models = FakeModels()
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    ranker = GeminiCauseRanker(client, "gemini-3.8-flash")
    sources = [CORPUS.get("SOP-QA-07 §7"), CORPUS.get("PF-2026-044")]
    causes = await ranker.rank("CNC-3", "chatter marks", ["reduce cutting load (3 of 10)"], sources)
    assert causes[0].citations == ["SOP-QA-07 §7"]
    model, prompt, config = models.calls[0]
    assert model == "gemini-3.8-flash" and config.response_schema is RankedCauses
    assert config.thinking_config.thinking_level.name == "LOW" and config.temperature is None
    assert "[SOP-QA-07 §7]" in prompt and "[PF-2026-044]" in prompt
    assert "- reduce cutting load (3 of 10)" in prompt


# Tools and API


async def test_tools_answer_with_sources_and_log_for_the_console() -> None:
    incidents = await reopened_incident()
    search, log = InMemoryKnowledgeSearch(CORPUS), KnowledgeLog()
    ranker = FakeRanker([cause("spindle bearing play", "SOP-QA-07 §7")])
    tools = KnowledgeToolkit(
        search, DiagnosisService(search, CORPUS, incidents, ranker), incidents, log
    )
    answer = await tools.lookup_sop("lockout steps before working on the machine")
    assert answer["found"] and answer["passages"][0]["cite"] == "SOP-MT-02 §2"
    assert answer["passages"][0]["safety"] is True

    suggestion = await tools.suggest_causes()  # machine from the open incident
    assert suggestion["ok"] and suggestion["machine"] == "CNC-3"
    assert suggestion["causes"][0] == {
        "rank": 1,
        "cause": "spindle bearing play",
        "confidence": "medium",
        "why": "because",
        "sources": ["SOP-QA-07 §7"],
    }
    assert any(s["cite"] == "SOP-MT-02 §2" for s in suggestion["screen_card"]["steps"])
    assert "safety_steps" not in suggestion  # read aloud when a fix is agreed
    kinds = [e.kind for e in log.recent()]
    assert kinds == ["diagnosis", "lookup"]  # newest first


async def test_knowledge_api_shows_backend_and_recent_answers() -> None:
    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"),
        erp=InMemoryErpGateway(),
        ledger=InMemoryActionLedger(),
        incident_repository=InMemoryIncidentRepository(),
    )
    body = TestClient(app.build()).get("/api/knowledge/recent").json()
    assert body == {"backend": "in-memory", "entries": []}
    assert datetime.now(UTC)  # keeps the import used across Python versions


async def test_agent_search_client_is_made_inside_the_serving_event_loop() -> None:
    import asyncio

    made_in = []

    def factory():
        made_in.append(asyncio.get_running_loop())
        return FakeSearchClient(["sop-qa-07-s7"])

    search = AgentSearchKnowledgeSearch(CORPUS, None, "serving", client_factory=factory)
    assert made_in == []  # nothing created at startup
    await search.search("chatter", 1)
    await search.search("chatter", 1)
    assert made_in == [asyncio.get_running_loop()]  # once, in this loop


async def test_why_question_without_an_incident_is_answered_from_the_sops() -> None:
    incidents = IncidentDesk(InMemoryIncidentRepository())
    search, log = InMemoryKnowledgeSearch(CORPUS), KnowledgeLog()
    tools = KnowledgeToolkit(
        search, DiagnosisService(search, CORPUS, incidents, FakeRanker()), incidents, log
    )
    answer = await tools.suggest_causes(machine="CNC-3", defect="chatter marks")
    assert answer["found"] and answer["passages"][0]["cite"].startswith("SOP-QA-07")
    assert "No incident is open on CNC-3" in answer["message"]

    unnamed = await tools.suggest_causes(defect="chatter marks")  # no machine, no incidents
    assert unnamed["found"] and "No incident is open." in unnamed["message"]

    nothing = await tools.suggest_causes()
    assert not nothing["ok"] and "Ask what defect" in nothing["message"]


async def test_a_slow_model_answer_gives_the_sources_instead_of_waiting(monkeypatch) -> None:
    import asyncio

    import app.knowledge.diagnosis as diagnosis

    class SlowModels:
        async def generate_content(self, model, contents, config):
            await asyncio.sleep(5)

    monkeypatch.setattr(diagnosis, "RANK_TIMEOUT_S", 0.05)
    ranker = GeminiCauseRanker(SimpleNamespace(aio=SimpleNamespace(models=SlowModels())), "m")
    incidents = await reopened_incident()
    result = await DiagnosisService(
        InMemoryKnowledgeSearch(CORPUS), CORPUS, incidents, ranker
    ).diagnose("CNC-3")
    assert result.causes == [] and result.sources and "did not answer" in result.note


async def test_warm_up_runs_one_search_and_never_raises() -> None:
    client = FakeSearchClient(["sop-mt-02-s2"])
    search = AgentSearchKnowledgeSearch(CORPUS, client, "serving")
    await search.warm_up()
    assert len(client.requests) == 1

    class Broken:
        async def search(self, request):
            raise ConnectionError("no network")

    await AgentSearchKnowledgeSearch(CORPUS, Broken(), "serving").warm_up()  # no exception
    await InMemoryKnowledgeSearch(CORPUS).warm_up()


async def test_lockout_is_read_once_per_incident_when_a_fix_is_agreed() -> None:
    from types import SimpleNamespace

    from app.knowledge.safety import SafetyBriefing
    from app.policy.consent import ConsentTracker
    from app.tools.plant_toolkit import PlantToolkit

    incidents = await reopened_incident()  # one fix already failed
    search = InMemoryKnowledgeSearch(CORPUS)
    safety = SafetyBriefing(CORPUS, incidents)
    ranker = FakeRanker([cause("spindle bearing play", "SOP-QA-07 §7")])
    knowledge = KnowledgeToolkit(
        search,
        DiagnosisService(search, CORPUS, incidents, ranker),
        incidents,
        KnowledgeLog(),
        safety=safety,
    )
    diagnosis = await knowledge.suggest_causes()
    assert diagnosis["screen_card"]["read_aloud"] is False and "say_for_safety" not in diagnosis

    consent, ctx = ConsentTracker(), SimpleNamespace(session=SimpleNamespace(id="s1"))
    from app.actions.desk import ActionDesk
    from app.actions.events import ActionEvents
    from app.actions.ledger import InMemoryActionLedger

    desk = ActionDesk(
        InMemoryErpGateway(),
        InMemoryActionLedger(),
        PolicyEngine(),
        ActionEvents(),
        incidents=incidents,
    )
    tools = PlantToolkit(desk, InMemoryErpGateway(), consent, incidents, safety.before_work)

    async def agree(fix: str) -> dict:
        proposal = await tools.propose_fix(fix, 10, 0, ctx, machine="CNC-3")
        consent.agent_spoke("s1")
        await asyncio.sleep(0.01)
        consent.heard("s1", "haan")
        return await tools.confirm_action(proposal["action_id"], ctx)

    first = await agree("replace spindle bearing")
    assert [s["cite"] for s in first["safety_steps"]] == ["SOP-MT-02 §2", "SOP-MT-02 §3"]
    assert "read every safety_steps entry aloud now" in first["message"]
    assert first["screen_card"]["read_aloud"] is True

    second = await agree("check coolant")  # same incident: named, not read
    assert second["safety_steps"] == []
    assert second["say_for_safety"] == "Lockout SOP-MT-02 follow karein, steps screen par hain."

    again = await knowledge.suggest_causes()
    assert again["say_for_safety"].startswith("Lockout SOP-MT-02")

    asked = await knowledge.lookup_sop("lockout steps before working on the machine")
    assert asked["screen_card"]["read_aloud"] is True  # asked directly: read in full

    new_job = await reopened_incident()  # a new incident is a new job
    fresh = SafetyBriefing(CORPUS, new_job)
    incident = await new_job.open_for_machine("CNC-3")
    assert (await fresh.before_work(incident.id))["safety_steps"]


async def test_lockout_read_on_request_counts_for_the_open_incident() -> None:
    from app.knowledge.safety import SafetyBriefing

    incidents = await reopened_incident()
    search = InMemoryKnowledgeSearch(CORPUS)
    tools = KnowledgeToolkit(
        search,
        DiagnosisService(search, CORPUS, incidents, FakeRanker([])),
        incidents,
        KnowledgeLog(),
    )
    asked = await tools.lookup_sop("lockout steps before working on the machine")
    read = {s["cite"] for s in asked["screen_card"]["steps"]}
    incident = await incidents.open_for_machine("CNC-3")
    briefing = await SafetyBriefing(CORPUS, incidents).before_work(incident.id)
    assert not {s["cite"] for s in briefing["safety_steps"]} & read  # not read twice
