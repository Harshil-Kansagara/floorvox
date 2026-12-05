from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod

from app.core.config import Settings
from app.incidents.desk import IncidentDesk
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.learned import LearnedFixes
from app.knowledge.search import KnowledgeSearch
from app.models.knowledge import (
    Diagnosis,
    LikelyCause,
    Passage,
    PassageKind,
    RankedCauses,
)

logger = logging.getLogger("floorvox.knowledge")

MAX_CAUSES = 2
RANK_TIMEOUT_S = 12.0  # live runs took ~7-8 s; past this, give the sources instead
MAX_SOURCES = 9
PAST_FIX_SLOTS = 3  # FloorVox's own closed incidents first, then the plant's earlier history

RANKING_PROMPT = """You help a CNC shop-floor supervisor find the cause of a quality defect.

Machine: {machine}
Defect: {defect}
Fixes already tried that FAILED their trial (do not suggest these again):
{tried}

Sources (the plant's SOPs and past fixes):
{sources}

Give at most two likely causes, most likely first, using ONLY these sources.
- Each cause must cite one or more source IDs exactly as written in square brackets above,
  for example "SOP-QA-07 §7" or "PF-2026-044".
- Prefer causes that explain why the failed fixes did not work; a past fix on the same machine
  with the same symptoms (IDs starting PF- or INC-) is strong evidence.
- If a past fix on this machine shows the same fix failing first and another fix then working,
  rank the fix that worked first, with "high" confidence. Prefer the most recent past fix.
- Confidence: "high" if a source ties the cause to these exact symptoms, including the failed
  fixes; "medium" if a source lists it as a usual cause; "low" otherwise.
- "why" is one short sentence a supervisor understands.
- If the sources do not support any cause, return an empty list."""

class CauseRanker(ABC):
    @abstractmethod
    async def rank(
        self, machine: str, defect: str, tried: list[str], sources: list[Passage]
    ) -> list[LikelyCause]: ...

class GeminiCauseRanker(CauseRanker):
    """Gemini Flash with structured output (RankedCauses)."""
    
    def __init__(self, client, model: str) -> None:
        self._client = client
        self._model = model
    
    @classmethod
    def from_settings(cls, settings: Settings) -> GeminiCauseRanker:
        from google import genai

        client = genai.Client(
            enterprise=True,
            project=settings.google_cloud_project,
            location=settings.text_model_location,
        )
        return cls(client, settings.text_model)
    
    async def rank(
        self, machine: str, defect: str, tried: list[str], sources: list[Passage]
    ) -> list[LikelyCause]:
        from google.genai import types

        prompt = RANKING_PROMPT.format(
            machine=machine,
            defect=defect,
            tried="\n".join(f"- {t}" for t in tried) or "- none yet",
            sources="\n\n".join(f"[{p.id}] {p.title}: {p.heading}\n{p.text}" for p in sources),
        )
        # Ranking a handful of passages needs little thinking; the default (high) took 13-39 s
        # in a live test. Temperature stays at the Gemini 3 default, as Google recommends.
        response = await asyncio.wait_for(
            self._client.aio.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=RankedCauses,
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                ),
            ),
            timeout=RANK_TIMEOUT_S,
        )
        parsed = response.parsed or RankedCauses.model_validate_json(response.text or "{}")
        return list(parsed.causes)

class UnavailableCauseRanker(CauseRanker):
    """Used when no Gemini project is configured (tests): FloorVox gives the sources only."""

    async def rank(self, machine, defect, tried, sources) -> list[LikelyCause]:
        raise RuntimeError("The diagnosis model is not configured.")

class DiagnosisService:
    def __init__(
        self,
        search: KnowledgeSearch,
        corpus: KnowledgeCorpus,
        incidents: IncidentDesk,
        ranker: CauseRanker,
        learned: LearnedFixes | None = None,
    ) -> None:
        self._search = search
        self._corpus = corpus
        self._incidents = incidents
        self._ranker = ranker
        self._learned = learned or LearnedFixes(incidents)

    @property
    def corpus(self) -> KnowledgeCorpus:
        return self._corpus

    async def diagnose(self, machine: str) -> Diagnosis:
        incident = await self._incidents.open_for_machine(machine)
        if incident is None:
            return Diagnosis(
                machine=machine,
                defect="",
                already_tried=[],
                causes=[],
                safety_steps=[],
                sources=[],
                note=f"There is no open incident on {machine}.",
            )
        defect = incident.defect
        failed = [
            f"{f.description} ({f.result.defective} of {f.result.trial_pieces} still defective)"
            for f in incident.fixes
            if f.result is not None and not f.result.passed
        ]
        sources = await self._sources(machine, defect, [f.description for f in incident.fixes])
        empty = Diagnosis(
            machine=machine,
            defect=defect,
            already_tried=failed,
            causes=[],
            safety_steps=[],
            sources=[],
        )
        if not sources:
            return empty.model_copy(update={"note": f"No SOP or past fix mentions {defect}."})
        try:
            proposed = await self._ranker.rank(machine, defect, failed, sources)
        except Exception as exc:  # the model is an aid: say so and still offer the sources
            logger.warning("diagnosis model failed", extra={"fields": {"error": str(exc)}})
            return empty.model_copy(
                update={
                    "sources": sources[:3],
                    "note": "The diagnosis model did not answer; these are the closest sources.",
                }
            )
        given = {p.id: p for p in sources}  # includes fixes FloorVox recorded itself
        causes = self._verified(proposed, set(given))
        cited = self._unique([given[c] for cause in causes for c in cause.citations])
        sop_docs = {p.doc_id for p in cited if p.kind == PassageKind.SOP}
        return Diagnosis(
            machine=machine,
            defect=defect,
            already_tried=failed,
            causes=causes,
            safety_steps=self._corpus.safety_steps(sop_docs) if sop_docs else [],
            sources=cited,
            note=None if causes else "The sources do not point to a cause FloorVox can cite.",
        )

    async def _sources(self, machine: str, defect: str, tried: list[str]) -> list[Passage]:
        """SOP sections plus, in their own reserved slots, the closest past fixes: a past fix
        on the same machine after the same failed fixes is the strongest evidence there is."""
        queries = [f"{defect} causes", f"{defect} keeps coming back after a fix"]
        queries += [f"{defect} {t} did not help" for t in tried]
        sop_searches = [self._search.search(q, 4, PassageKind.SOP) for q in queries]
        fix_query = " ".join([defect, machine, *tried])
        *sop_results, history, learned = await asyncio.gather(
            *sop_searches,
            self._search.search(fix_query, PAST_FIX_SLOTS, PassageKind.PAST_FIX),
            self._learned.for_incident(machine, defect),
        )
        fixes = self._unique([*learned, *(h.passage for h in history)])[:PAST_FIX_SLOTS]
        sops = self._unique([h.passage for r in sop_results for h in r if not h.passage.safety])
        return sops[: MAX_SOURCES - PAST_FIX_SLOTS] + fixes

    @staticmethod
    def _verified(causes: list[LikelyCause], allowed: set[str]) -> list[LikelyCause]:
        checked = []
        for cause in causes:
            citations = [c.strip() for c in cause.citations if c.strip() in allowed]
            if citations:
                checked.append(cause.model_copy(update={"citations": citations}))
            else:
                logger.info("dropped uncited cause", extra={"fields": {"cause": cause.cause}})
            if len(checked) == MAX_CAUSES:
                break
        return checked

    @staticmethod
    def _unique(passages: list[Passage]) -> list[Passage]:
        seen, out = set(), []
        for p in passages:
            if p.id not in seen:
                seen.add(p.id)
                out.append(p)
        return out