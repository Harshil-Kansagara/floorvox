from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Self

from app.models.incidents import Incident

COLLECTION = "incidents"

class IncidentRepository(ABC):
    @abstractmethod
    async def save(self, incident: Incident) -> None: ...

    @abstractmethod
    async def get(self, incident_id: str) -> Incident | None: ...

    @abstractmethod
    async def recent(self, limit: int = 50) -> list[Incident]:
        """Newest first."""

    async def open_for_machine(self, machine: str) -> Incident | None:
        for incident in await self.recent(200):
            if incident.machine == machine and incident.status.open:
                return incident
        return None

    @abstractmethod
    async def clear(self) -> int:
        """Deletes every incident; used only to reset the demo."""
        
class InMemoryIncidentRepository(IncidentRepository):
    def __init__(self) -> None:
        self._items: dict[str, Incident] = {}

    async def save(self, incident: Incident) -> None:
        self._items[incident.id] = incident.model_copy(deep=True)

    async def get(self, incident_id: str) -> Incident | None:
        item = self._items.get(incident_id)
        return item.model_copy(deep=True) if item else None

    async def recent(self, limit: int = 50) -> list[Incident]:
        ordered = sorted(self._items.values(), key=lambda i: i.opened_at, reverse=True)
        return [i.model_copy(deep=True) for i in ordered[:limit]]

    async def clear(self) -> int:
        count = len(self._items)
        self._items.clear()
        return count

class FirestoreIncidentRepository(IncidentRepository):
    def __init__(self, client) -> None:  # google.cloud.firestore.AsyncClient
        self._collection = client.collection(COLLECTION)

    @classmethod
    def from_settings(cls, project: str, database: str) -> Self:
        from google.cloud import firestore

        return cls(firestore.AsyncClient(project=project, database=database))

    async def save(self, incident: Incident) -> None:
        await self._collection.document(incident.id).set(incident.model_dump(mode="json"))

    async def get(self, incident_id: str) -> Incident | None:
        snapshot = await self._collection.document(incident_id).get()
        return Incident.model_validate(snapshot.to_dict()) if snapshot.exists else None

    async def recent(self, limit: int = 50) -> list[Incident]:
        query = self._collection.order_by("opened_at", direction="DESCENDING").limit(limit)
        return [Incident.model_validate(doc.to_dict()) async for doc in query.stream()]

    async def clear(self) -> int:
        count = 0
        async for doc in self._collection.stream():
            await doc.reference.delete()
            count += 1
        return count