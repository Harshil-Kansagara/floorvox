"""Where the action log and incidents are kept, by environment."""

import pytest

from app.actions.factory import ActionLedgerFactory
from app.actions.ledger import FirestoreActionLedger, InMemoryActionLedger
from app.core.config import Settings
from app.incidents.factory import IncidentRepositoryFactory
from app.incidents.repository import FirestoreIncidentRepository, InMemoryIncidentRepository

FACTORIES = [
    (ActionLedgerFactory, InMemoryActionLedger, FirestoreActionLedger),
    (IncidentRepositoryFactory, InMemoryIncidentRepository, FirestoreIncidentRepository),
]


@pytest.mark.parametrize(("factory", "memory", "firestore"), FACTORIES)
def test_tests_use_memory_even_with_a_project(factory, memory, firestore) -> None:
    settings = Settings(_env_file=None, app_env="test", google_cloud_project="p")
    assert isinstance(factory(settings).build(), memory)


@pytest.mark.parametrize(("factory", "memory", "firestore"), FACTORIES)
def test_a_project_means_firestore(factory, memory, firestore, monkeypatch) -> None:
    monkeypatch.setattr(firestore, "from_settings", classmethod(lambda cls, p, d: (p, d)))
    settings = Settings(_env_file=None, app_env="local", google_cloud_project="p")
    assert factory(settings).build() == ("p", settings.firestore_database)


@pytest.mark.parametrize(("factory", "memory", "firestore"), FACTORIES)
def test_cloud_run_without_a_project_fails_loudly(factory, memory, firestore) -> None:
    settings = Settings(_env_file=None, app_env="cloud", google_cloud_project="")
    with pytest.raises(RuntimeError, match="GOOGLE_CLOUD_PROJECT"):
        factory(settings).build()
