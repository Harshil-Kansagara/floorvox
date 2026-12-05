from __future__ import annotations

from app.incidents.desk import IncidentDesk
from app.knowledge.corpus import LOCKOUT_SOP, KnowledgeCorpus
from app.models.knowledge import Passage

TITLE = "Safety steps"


class SafetyBriefing:
    def __init__(self, corpus: KnowledgeCorpus, incidents: IncidentDesk) -> None:
        self._corpus = corpus
        self._incidents = incidents

    async def before_work(self, incident_id: str) -> dict:
        """The lockout steps when a fix is agreed: in full the first time in this incident
        (recorded as read), otherwise named in one line. A new incident is a new job."""
        steps = self._corpus.safety_steps({LOCKOUT_SOP})
        already = await self._incidents.safety_already_read(incident_id, [p.id for p in steps])
        to_read = [p for p in steps if p.id not in already]
        reply = {
            "safety_steps": [{"cite": p.id, "text": p.text} for p in to_read],
            "screen_card": self._card(steps, read_aloud=bool(to_read)),
        }
        if not to_read:
            reply["say_for_safety"] = self._line(steps)
        return reply

    async def with_diagnosis(self, incident_id: str, steps: list[Passage]) -> dict:
        """Safety steps behind the suggested causes: on the screen only. If they were already
        read in this incident, the agent names them in one line."""
        if not steps:
            return {}
        incident = await self._incidents.get(incident_id)
        read = set(incident.safety_read) if incident else set()
        reply: dict = {"screen_card": self._card(steps, read_aloud=False)}
        if repeat := [p for p in steps if p.id in read]:
            reply["say_for_safety"] = self._line(repeat)
        return reply

    @staticmethod
    def _card(steps: list[Passage], read_aloud: bool) -> dict:
        return {
            "title": TITLE,
            "read_aloud": read_aloud,
            "steps": [{"cite": p.id, "heading": p.heading, "text": p.text} for p in steps],
        }

    @staticmethod
    def _line(steps: list[Passage]) -> str:
        docs = sorted({p.doc_id for p in steps})
        names = ", ".join(f"Lockout {d}" if d == LOCKOUT_SOP else d for d in docs)
        return f"{names} follow karein, steps screen par hain."
