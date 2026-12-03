from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Self

from app.models.erp import ErpDocRef
from app.models.incidents import Incident

ERP_FIELDS = {"erp_ref", "erp_error"}

COLLECTION = "incidents"


class IncidentRepository(ABC):
    @abstractmethod
    async def save(self, incident: Incident) -> None:
        """Saves the lifecycle; keeps the stored ERP link fields."""

    @abstractmethod
    async def set_erp_link(
        self, incident_id: str, ref: ErpDocRef | None, error: str | None
    ) -> None: ...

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
        stored = self._items.get(incident.id)
        erp = {f: getattr(stored, f) for f in ERP_FIELDS} if stored else {}
        self._items[incident.id] = incident.model_copy(deep=True, update=erp)

    async def set_erp_link(
        self, incident_id: str, ref: ErpDocRef | None, error: str | None
    ) -> None:
        if incident_id in self._items:
            self._items[incident_id].erp_ref, self._items[incident_id].erp_error = ref, error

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
        data = incident.model_dump(mode="json", exclude=ERP_FIELDS)
        await self._collection.document(incident.id).set(data, merge=True)

    async def set_erp_link(
        self, incident_id: str, ref: ErpDocRef | None, error: str | None
    ) -> None:
        await self._collection.document(incident_id).update(
            {"erp_ref": ref.model_dump(mode="json") if ref else None, "erp_error": error}
        )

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