from __future__ import annotations

from fastapi import APIRouter

from app.knowledge.log import KnowledgeLog
from app.knowledge.search import KnowledgeSearch
from app.models.knowledge import KnowledgeEntry


class KnowledgeController:
    def __init__(self, log: KnowledgeLog, search: KnowledgeSearch) -> None:
        self._log = log
        self._search = search
        self.router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
        self.router.add_api_route("/recent", self.recent, methods=["GET"])

    def recent(self) -> dict:
        entries: list[KnowledgeEntry] = self._log.recent()
        return {"backend": self._search.backend, "entries": entries}
