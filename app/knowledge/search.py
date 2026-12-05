from __future__ import annotations

import logging
import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Callable

from app.knowledge.corpus import KnowledgeCorpus
from app.models.knowledge import PassageKind, SearchHit

logger = logging.getLogger("floorvox.knowledge")

_WORD = re.compile(r"[a-z0-9]+")
_STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "before",
    "by",
    "can",
    "do",
    "does",
    "for",
    "from",
    "has",
    "have",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "our",
    "should",
    "so",
    "that",
    "the",
    "then",
    "this",
    "to",
    "was",
    "we",
    "what",
    "when",
    "which",
    "who",
    "why",
    "with",
}


def _terms(text: str) -> list[str]:
    words = (w for w in _WORD.findall(text.lower()) if w not in _STOP)
    return [w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words]


class KnowledgeSearch(ABC):
    backend: str

    async def warm_up(self) -> None:
        """Makes the first real search fast; nothing to do for local backends."""

    @abstractmethod
    async def search(
        self, query: str, limit: int = 3, kind: PassageKind | None = None
    ) -> list[SearchHit]: ...


class InMemoryKnowledgeSearch(KnowledgeSearch):
    """BM25 over the corpus: good enough for a few dozen passages, and fully offline."""

    backend = "in-memory"

    def __init__(self, corpus: KnowledgeCorpus, k1: float = 1.4, b: float = 0.75) -> None:
        self._corpus = corpus
        self._k1, self._b = k1, b
        self._docs = {
            p.id: Counter(_terms(f"{p.title} {p.heading} {p.heading} {p.text}"))
            for p in corpus.passages
        }
        self._avg = sum(sum(c.values()) for c in self._docs.values()) / max(len(self._docs), 1)
        df = Counter(t for c in self._docs.values() for t in c)
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    async def search(
        self, query: str, limit: int = 3, kind: PassageKind | None = None
    ) -> list[SearchHit]:
        terms = _terms(query)
        scored = []
        for passage in self._corpus.passages:
            if kind and passage.kind != kind:
                continue
            counts = self._docs[passage.id]
            length = sum(counts.values())
            score = 0.0
            for t in terms:
                f = counts.get(t, 0)
                if f:
                    norm = f + self._k1 * (1 - self._b + self._b * length / self._avg)
                    score += self._idf[t] * f * (self._k1 + 1) / norm
            if score > 0:
                scored.append(SearchHit(passage=passage, score=round(score, 3)))
        return sorted(scored, key=lambda h: h.score, reverse=True)[:limit]


class AgentSearchKnowledgeSearch(KnowledgeSearch):
    """Agent Search (Vertex AI Search) app over the same passages; see setup_agent_search.py."""

    backend = "agent-search"

    def __init__(
        self,
        corpus: KnowledgeCorpus,
        client,
        serving_config: str,
        client_factory: Callable[[], object] | None = None,
    ) -> None:
        self._corpus = corpus
        self._client = client  # discoveryengine_v1.SearchServiceAsyncClient
        self._client_factory = client_factory
        self._serving_config = serving_config

    def _search_client(self):
        """gRPC async clients bind to the event loop they are created in, so the real client is
        made on first use, inside the loop that serves requests, not at startup."""
        if self._client is None and self._client_factory is not None:
            self._client = self._client_factory()
        return self._client

    @classmethod
    def from_settings(cls, corpus: KnowledgeCorpus, project: str, location: str, engine: str):
        from google.api_core.client_options import ClientOptions
        from google.cloud import discoveryengine_v1 as de

        endpoint = (
            "discoveryengine.googleapis.com"
            if location == "global"
            else f"{location}-discoveryengine.googleapis.com"
        )
        serving_config = (
            f"projects/{project}/locations/{location}/collections/default_collection/"
            f"engines/{engine}/servingConfigs/default_search"
        )
        return cls(
            corpus,
            None,
            serving_config,
            client_factory=lambda: de.SearchServiceAsyncClient(
                client_options=ClientOptions(api_endpoint=endpoint)
            ),
        )

    async def warm_up(self) -> None:
        """Connects and authenticates before the supervisor's first question: the first search
        of a process took 4.3 s in a live run, later ones about 0.4 s."""
        try:
            await self.search("lockout", 1)
        except Exception:  # a warm-up must never break a session
            logger.warning("knowledge warm-up failed", exc_info=True)

    async def search(
        self, query: str, limit: int = 3, kind: PassageKind | None = None
    ) -> list[SearchHit]:
        from google.cloud import discoveryengine_v1 as de

        request = de.SearchRequest(
            serving_config=self._serving_config, query=query, page_size=max(limit * 3, 10)
        )
        pager = await self._search_client().search(request=request)
        hits: list[SearchHit] = []
        rank = 0
        async for result in pager:
            passage = self._corpus.get(result.document.id)
            if passage is None:  # in Agent Search but not in this build's corpus: skip it
                logger.warning("unknown search result", extra={"fields": {"id": result.id}})
                continue
            if kind and passage.kind != kind:
                continue
            rank += 1
            hits.append(SearchHit(passage=passage, score=round(1 / rank, 3)))
            if len(hits) == limit:
                break
        return hits
