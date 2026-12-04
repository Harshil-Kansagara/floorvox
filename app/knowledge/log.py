from __future__ import annotations

from collections import deque

from app.models.knowledge import KnowledgeEntry


class KnowledgeLog:
    def __init__(self, size: int = 20) -> None:
        self._entries: deque[KnowledgeEntry] = deque(maxlen=size)

    def add(self, entry: KnowledgeEntry) -> None:
        self._entries.appendleft(entry)

    def recent(self) -> list[KnowledgeEntry]:
        return list(self._entries)
