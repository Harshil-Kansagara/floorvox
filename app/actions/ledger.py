from abc import ABC, abstractmethod
from typing import Self

from app.models.actions import Action


COLLECTION = "actions"

class ActionLedger(ABC):
    @abstractmethod
    async def save(self, action: Action) -> None: ...
    
    @abstractmethod
    async def get(self, action_id: str) -> Action | None: ...

    @abstractmethod
    async def recent(self, limit: int = 100) -> list[Action]:
        """Newest first."""
    
    @abstractmethod
    async def clear(self) -> int:
        """Deletes every action; used only to reset the demo. Returns how many were deleted."""

class InMemoryActionLedger(ActionLedger):
    def __init__(self) -> None:
        self._actions: dict[str, Action] = {}

    async def save(self, action: Action) -> None:
        self._actions[action.id] = action.model_copy(deep=True)
    
    async def get(self, action_id: str) -> Action | None:
        action = self._actions.get(action_id)
        return action.model_copy(deep=True) if action else None
    
    async def recent(self, limit: int = 100) -> list[Action]:
        ordered = sorted(self._actions.values(), key=lambda a: a.proposed_at, reverse=True)
        return [a.model_copy(deep=True) for a in ordered[:limit]]

    async def clear(self) -> int:
        count = len(self._actions)
        self._actions.clear()
        return count

class FirestoreActionLedger(ActionLedger):
    """One document per action in the `actions` collection of the FloorVox database."""

    def __init__(self, client) -> None:  # google.cloud.firestore.AsyncClient
        self._collection = client.collection(COLLECTION)

    @classmethod
    def from_settings(cls, project: str, database: str) -> Self:
        from google.cloud import firestore

        return cls(firestore.AsyncClient(project=project, database=database))

    async def save(self, action: Action) -> None:
        await self._collection.document(action.id).set(action.model_dump(mode="json"))

    async def get(self, action_id: str) -> Action | None:
        snapshot = await self._collection.document(action_id).get()
        return Action.model_validate(snapshot.to_dict()) if snapshot.exists else None

    async def recent(self, limit: int = 100) -> list[Action]:
        query = self._collection.order_by("proposed_at", direction="DESCENDING").limit(limit)
        return [Action.model_validate(doc.to_dict()) async for doc in query.stream()]
    
    async def clear(self) -> int:
        count = 0
        async for doc in self._collection.stream():
            await doc.reference.delete()
            count += 1
        return count