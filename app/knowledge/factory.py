from __future__ import annotations

import logging

from app.core.config import Settings
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.search import (
    AgentSearchKnowledgeSearch,
    InMemoryKnowledgeSearch,
    KnowledgeSearch,
)

logger = logging.getLogger("floorvox.knowledge")


class KnowledgeSearchFactory:
    """Agent Search when a search app is configured; otherwise the same documents in memory.

    Unlike the ERP, falling back is allowed on Cloud Run: the passages are identical either way,
    and the console shows which backend answered.
    """

    def __init__(self, settings: Settings, corpus: KnowledgeCorpus) -> None:
        self._settings = settings
        self._corpus = corpus

    def build(self) -> KnowledgeSearch:
        s = self._settings
        if s.agent_search_engine and s.google_cloud_project and s.app_env != "test":
            search = AgentSearchKnowledgeSearch.from_settings(
                self._corpus, s.google_cloud_project, s.agent_search_location, s.agent_search_engine
            )
        else:
            search = InMemoryKnowledgeSearch(self._corpus)
        logger.info("knowledge backend", extra={"fields": {"backend": search.backend}})
        return search