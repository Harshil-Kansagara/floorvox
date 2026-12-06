"""Closed incidents become past fixes that the next diagnosis and lookups can cite."""

from app.actions.desk import ActionDesk
from app.actions.events import ActionEvents
from app.actions.ledger import InMemoryActionLedger
from app.erp.memory import InMemoryErpGateway
from app.incidents.desk import IncidentDesk
from app.incidents.repository import InMemoryIncidentRepository
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.diagnosis import CauseRanker, DiagnosisService
from app.knowledge.learned import LearnedFixes, past_fix_from
from app.knowledge.log import KnowledgeLog
from app.knowledge.search import InMemoryKnowledgeSearch
from app.models.knowledge import Confidence, LikelyCause, PassageKind
from app.policy.engine import PolicyEngine
from app.tools.knowledge_toolkit import KnowledgeToolkit

CORPUS = KnowledgeCorpus.from_folder()


def make():
    incidents = IncidentDesk(InMemoryIncidentRepository())
    desk = ActionDesk(
        InMemoryErpGateway(),
        InMemoryActionLedger(),
        PolicyEngine(),
        ActionEvents(),
        incidents=incidents,
    )
    return desk, incidents


async def yes(desk: ActionDesk, proposal) -> None:
    assert proposal.ok, proposal.message
    await desk.confirm(proposal.action.id, "supervisor (voice)", "haan")


async def close_one_incident(desk: ActionDesk) -> None:
    """The deck's story: reduce load fails 3 of 10, bearing replacement passes 0 of 10."""
    await yes(
        desk,
        await desk.propose_rejection("s", "CNC-3", "B-217", 20, "chatter marks", new_report=True),
    )
    await yes(desk, await desk.propose_fix("s", "CNC-3", "reduce cutting load", 10, 0, ""))
    await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 3))
    await yes(desk, await desk.propose_fix("s", "CNC-3", "replace spindle bearing", 10, 0, ""))
    await yes(desk, await desk.propose_verification("s", "CNC-3", 10, 0))


async def test_a_closed_incident_becomes_a_citable_past_fix() -> None:
    desk, incidents = make()
    await close_one_incident(desk)
    closed = (await incidents.recent())[0]
    fix = past_fix_from(closed)
    assert fix.id == closed.id and fix.kind == PassageKind.PAST_FIX and fix.machine == "CNC-3"
    assert fix.heading == "chatter marks on CNC-3: fixed by replace spindle bearing"
    assert "reduce cutting load (failed: 3 of 10 still with chatter marks)" in fix.text
    assert "passed: 0 of 10 with chatter marks" in fix.text


async def test_open_or_unverified_incidents_teach_nothing() -> None:
    desk, incidents = make()
    await yes(
        desk,
        await desk.propose_rejection("s", "CNC-3", "B-217", 20, "chatter marks", new_report=True),
    )
    assert past_fix_from((await incidents.recent())[0]) is None
    assert await LearnedFixes(incidents).passages() == []


class RecordingRanker(CauseRanker):
    def __init__(self) -> None:
        self.sources: list[str] = []

    async def rank(self, machine, defect, tried, sources):
        self.sources = [p.id for p in sources]
        learned = next(p.id for p in sources if p.id.startswith("INC-"))
        return [
            LikelyCause(
                cause="spindle bearing play",
                confidence=Confidence.HIGH,
                why="The same chatter on CNC-3 was fixed by a new bearing last time.",
                citations=[learned, "SOP-QA-07 §7"],
            )
        ]


async def test_the_next_incident_on_the_same_machine_cites_the_learned_fix() -> None:
    desk, incidents = make()
    await close_one_incident(desk)
    first = (await incidents.recent())[0].id
    await yes(
        desk,
        await desk.propose_rejection("s", "CNC-3", "B-217", 15, "chatter marks", new_report=True),
    )

    ranker = RecordingRanker()
    search = InMemoryKnowledgeSearch(CORPUS)
    result = await DiagnosisService(search, CORPUS, incidents, ranker).diagnose("CNC-3")

    assert ranker.sources.count(first) == 1 and "PF-2026-044" in ranker.sources
    assert result.causes[0].citations == [first, "SOP-QA-07 §7"]
    assert first in {p.id for p in result.sources}  # verified though it is not in knowledge/


async def test_lookup_finds_fixes_floorvox_recorded() -> None:
    desk, incidents = make()
    await close_one_incident(desk)
    first = (await incidents.recent())[0].id
    search = InMemoryKnowledgeSearch(CORPUS)
    tools = KnowledgeToolkit(
        search,
        DiagnosisService(search, CORPUS, incidents, RecordingRanker()),
        incidents,
        KnowledgeLog(),
    )
    answer = await tools.lookup_sop("has CNC-3 had chatter marks before, what fixed it")
    cites = [p["cite"] for p in answer["passages"]]
    assert first in cites and len(cites) == 4  # three from the documents, one learned
