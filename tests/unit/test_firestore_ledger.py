"""FirestoreActionLedger against a minimal fake of the Firestore async client."""

from datetime import UTC, datetime, timedelta

from app.actions.ledger import FirestoreActionLedger
from app.models.actions import Action, ActionKind


class FakeSnapshot:
    def __init__(self, data: dict | None) -> None:
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return self._data


class FakeDoc:
    def __init__(self, store: dict, key: str) -> None:
        self._store, self._key = store, key

    async def set(self, data: dict, merge: bool = False) -> None:
        self._store[self._key] = {**self._store.get(self._key, {}), **data} if merge else data

    async def update(self, data: dict) -> None:
        self._store[self._key].update(data)

    async def get(self) -> FakeSnapshot:
        return FakeSnapshot(self._store.get(self._key))


class FakeQuery:
    def __init__(self, store: dict, field: str, limit: int | None = None) -> None:
        self._store, self._field, self._limit = store, field, limit

    def limit(self, n: int) -> "FakeQuery":
        return FakeQuery(self._store, self._field, n)

    async def stream(self):
        rows = sorted(self._store.values(), key=lambda d: d[self._field], reverse=True)
        for row in rows[: self._limit]:
            yield FakeSnapshot(row)


class FakeCollection:
    def __init__(self) -> None:
        self.store: dict = {}

    def document(self, key: str) -> FakeDoc:
        return FakeDoc(self.store, key)

    def order_by(self, field: str, direction: str) -> FakeQuery:
        assert direction == "DESCENDING"
        return FakeQuery(self.store, field)


class FakeClient:
    def __init__(self) -> None:
        self.collections: dict[str, FakeCollection] = {}

    def collection(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


def action(n: int) -> Action:
    return Action(
        id=f"ACT-{n}",
        kind=ActionKind.REJECTION,
        title=f"Rejection {n}",
        read_back="",
        proposed_at=datetime(2026, 12, 3, tzinfo=UTC) + timedelta(minutes=n),
    )


async def test_round_trip_and_newest_first() -> None:
    client = FakeClient()
    ledger = FirestoreActionLedger(client)
    for n in (1, 2, 3):
        await ledger.save(action(n))
    stored = client.collections["actions"].store["ACT-2"]
    assert isinstance(stored["proposed_at"], str)  # JSON-safe for Firestore
    assert (await ledger.get("ACT-2")).title == "Rejection 2"
    assert await ledger.get("ACT-9") is None
    assert [a.id for a in await ledger.recent(2)] == ["ACT-3", "ACT-2"]
