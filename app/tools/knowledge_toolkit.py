from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.incidents.desk import IncidentDesk, MachineUnclear
from app.knowledge.diagnosis import DiagnosisService
from app.knowledge.learned import LearnedFixes
from app.knowledge.log import KnowledgeLog
from app.knowledge.safety import SafetyBriefing
from app.knowledge.search import KnowledgeSearch
from app.models.knowledge import KnowledgeEntry, Passage

TEXT_LIMIT = 700  # characters per passage sent to the voice model

def _cited(p: Passage) -> dict:
    text = p.text if p.safety or len(p.text) <= TEXT_LIMIT else p.text[:TEXT_LIMIT] + "…"
    return {"cite": p.id, "title": p.title, "heading": p.heading, "text": text, "safety": p.safety}


class KnowledgeToolkit:
    def __init__(
        self,
        search: KnowledgeSearch,
        diagnosis: DiagnosisService,
        incidents: IncidentDesk,
        log: KnowledgeLog,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        learned: LearnedFixes | None = None,
        safety: SafetyBriefing | None = None,
    ) -> None:
        self._search = search
        self._diagnosis = diagnosis
        self._incidents = incidents
        self._log = log
        self._now = clock
        self._learned = learned or LearnedFixes(incidents)
        self._safety_briefing = safety or SafetyBriefing(diagnosis.corpus, incidents)

    def tools(self) -> list:
        return [self.lookup_sop, self.suggest_causes]

    async def _general_answer(self, defect: str, machine: str = "") -> dict:
        """No open incident: answer from the SOPs instead of stopping at "no incident"."""
        if not defect.strip():
            return {
                "ok": False,
                "message": "No incident is open. Ask what defect they mean, then call lookup_sop.",
            }
        answer = await self.lookup_sop(f"{defect} causes")
        answer["message"] = (
            f"No incident is open{' on ' + machine if machine else ''}. Answer from these SOP "
            "passages, then offer to record a rejection if parts are being rejected now."
        )
        return answer

    async def lookup_sop(self, question: str) -> dict:
        """Searches the plant's SOPs, machine card and past fixes, including fixes FloorVox
        recorded itself (IDs starting INC-). Use it for any question about
        how to do something, why a defect happens, limits, spares or earlier fixes. Answer only
        from the returned passages and name the source; never answer from general knowledge.

        Args:
            question: The supervisor's question, translated to short English,
                e.g. "chatter keeps coming back after insert change".
        """
        started = time.perf_counter()
        hits, learned = await asyncio.gather(
            self._search.search(question, 3), self._learned.search(question, 1)
        )
        ms = int((time.perf_counter() - started) * 1000)
        # A fix FloorVox recorded itself is added when it matches the question.
        passages = [h.passage for h in hits] + [h.passage for h in learned]
        self._log.add(
            KnowledgeEntry(
                at=self._now(),
                kind="lookup",
                asked=question,
                backend=self._search.backend,
                ms=ms,
                sources=[p.id for p in passages],
                summary=passages[0].heading if passages else "nothing found",
            )
        )
        if not passages:
            return {"found": False, "message": "No plant document covers this. Say so."}
        reply = {
            "found": True,
            "passages": [_cited(p) for p in passages],
            "instruction": "Answer briefly from these passages and name the source, e.g. "
            "'SOP-QA-07 section 7 મુજબ…'. Read any passage with safety=true word for word.",
        }
        # Asked directly, safety steps are always read in full; the screen shows them too.
        if safety := [p for p in passages if p.safety]:
            reply["screen_card"] = {
                "title": "Safety steps",
                "read_aloud": True,
                "steps": [{"cite": p.id, "heading": p.heading, "text": p.text} for p in safety],
            }
            await self._note_safety_read([p.id for p in safety])
        return reply

    async def _note_safety_read(self, passage_ids: list[str]) -> None:
        """Safety steps read on request count as this incident's full reading, so agreeing the
        fix afterwards only names them instead of reading them a second time."""
        try:
            machine = await self._incidents.resolve_machine("")
        except MachineUnclear:
            return
        incident = await self._incidents.open_for_machine(machine) if machine else None
        if incident:
            await self._incidents.safety_already_read(incident.id, passage_ids)

    async def suggest_causes(self, machine: str = "", defect: str = "") -> dict:
        """Suggests the two most likely causes of the open incident's defect, from the plant's
        SOPs and past fixes, skipping fixes that already failed. Use it when an incident is
        reopened, or when the supervisor asks why the defect happens or what to check next.
        With no open incident it answers from the SOPs for the defect instead.

        Args:
            machine: Machine ID, e.g. "CNC-3". Leave empty if the supervisor did not name one.
            defect: The defect in short English, e.g. "chatter marks". Used when no incident
                is open.
        """
        try:
            machine = await self._incidents.resolve_machine(machine)
        except MachineUnclear:
            return await self._general_answer(defect)
        incident = await self._incidents.open_for_machine(machine)
        if incident is None:
            return await self._general_answer(defect, machine)
        started = time.perf_counter()
        result = await self._diagnosis.diagnose(machine)
        ms = int((time.perf_counter() - started) * 1000)
        self._log.add(
            KnowledgeEntry(
                at=self._now(),
                kind="diagnosis",
                asked=f"{machine}: {result.defect or 'no open incident'}",
                backend=self._search.backend,
                ms=ms,
                sources=[p.id for p in result.sources],
                summary="; ".join(f"{c.cause} ({c.confidence.value})" for c in result.causes)
                or (result.note or ""),
            )
        )
        reply: dict = {
            "ok": bool(result.causes),
            "machine": machine,
            "defect": result.defect,
            "already_tried": result.already_tried,
            "causes": [
                {
                    "rank": i + 1,
                    "cause": c.cause,
                    "confidence": c.confidence.value,
                    "why": c.why,
                    "sources": c.citations,
                }
                for i, c in enumerate(result.causes)
            ],
        }
        reply.update(await self._safety(incident.id, result.safety_steps))
        reply.pop("safety_steps", None)  # read when the fix is agreed, not with the causes
        if result.note:
            reply["message"] = result.note
        if not result.causes and result.sources:
            reply["closest_sources"] = [_cited(p) for p in result.sources]
        reply["instruction"] = (
            "Say each cause with its confidence and its source. Offer the first as the next fix "
            "(propose_fix once the supervisor agrees). Do not read safety steps now: the screen "
            "shows them, and they are read aloud when a fix is agreed. If say_for_safety is "
            "given, say that one line (in Gujarati if the supervisor speaks Gujarati: 'steps "
            "screen પર છે'). Never read screen_card aloud."
        )
        return reply

    async def _safety(self, incident_id: str, steps: list[Passage]) -> dict:
        return await self._safety_briefing.with_diagnosis(incident_id, steps)
