"""Agent Search setup and backend choice, with fake Google clients."""

import json
from types import SimpleNamespace

from google.api_core.exceptions import NotFound

from app.core.config import Settings
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.factory import KnowledgeSearchFactory
from app.knowledge.search import AgentSearchKnowledgeSearch, InMemoryKnowledgeSearch
from scripts.setup_agent_search import ENGINE_ID, AgentSearchSetup

CORPUS = KnowledgeCorpus.from_folder()
COLLECTION = "projects/p/locations/global/collections/default_collection"


class Done:
    def __init__(self, result=None) -> None:
        self._result = result

    def result(self, timeout=None):
        return self._result


class FakeStores:
    def __init__(self, exists: bool) -> None:
        self.exists, self.created = exists, []

    def get_data_store(self, name):
        if not self.exists:
            raise NotFound("no data store")

    def create_data_store(self, parent, data_store, data_store_id):
        self.created.append((parent, data_store, data_store_id))
        return Done()


class FakeEngines:
    def __init__(self, exists: bool) -> None:
        self.exists, self.created = exists, []

    def get_engine(self, name):
        if not self.exists:
            raise NotFound("no engine")

    def create_engine(self, parent, engine, engine_id):
        self.created.append((engine, engine_id))
        return Done()


class FakeDocuments:
    def __init__(self, stored: list[str] | None = None) -> None:
        self.requests, self.deleted, self.stored = [], [], stored or []

    def import_documents(self, request):
        self.requests.append(request)
        return Done(SimpleNamespace(error_samples=[]))

    def list_documents(self, parent):
        return [SimpleNamespace(name=f"{parent}/documents/{doc_id}") for doc_id in self.stored]

    def delete_document(self, name):
        self.deleted.append(name.rsplit("/", 1)[-1])


def setup(exists: bool, dry_run: bool):
    stores, engines, docs = FakeStores(exists), FakeEngines(exists), FakeDocuments()
    run = AgentSearchSetup(stores, engines, docs, COLLECTION, "floorvox-knowledge", dry_run)
    return run, stores, engines, docs


def test_first_run_creates_store_imports_every_passage_and_creates_the_app() -> None:
    run, stores, engines, docs = setup(exists=False, dry_run=False)
    run.run(CORPUS)

    _, store, store_id = stores.created[0]
    schema = json.loads(store.starting_schema.json_schema)
    assert store_id == "floorvox-knowledge" and schema["properties"]["text"]["searchable"]
    for name, field in schema["properties"].items():  # rule Agent Search enforces on create
        if "keyPropertyMapping" in field:
            assert not {"searchable", "indexable"} & set(field), name

    request = docs.requests[0]
    assert request.parent == f"{COLLECTION}/dataStores/floorvox-knowledge/branches/default_branch"
    imported = {d.id: json.loads(d.json_data) for d in request.inline_source.documents}
    assert len(imported) == len(CORPUS.passages)
    assert imported["sop-qa-07-s7"]["passage_id"] == "SOP-QA-07 §7"
    assert request.reconciliation_mode.name == "INCREMENTAL"  # the only mode inline imports allow

    engine, engine_id = engines.created[0]
    assert engine_id == ENGINE_ID and list(engine.data_store_ids) == ["floorvox-knowledge"]


def test_rerun_keeps_existing_resources_reimports_and_removes_retired_sections() -> None:
    run, stores, engines, docs = setup(exists=True, dry_run=False)
    docs.stored = ["sop-qa-07-s7", "sop-qa-99-s1"]  # the second was removed from knowledge/
    run.run(CORPUS)
    assert stores.created == [] and engines.created == [] and len(docs.requests) == 1
    assert docs.deleted == ["sop-qa-99-s1"]


def test_check_changes_nothing() -> None:
    run, stores, engines, docs = setup(exists=False, dry_run=True)
    run.run(CORPUS)
    assert stores.created == [] and engines.created == [] and docs.requests == []


def test_backend_is_in_memory_until_an_app_is_configured(monkeypatch) -> None:
    local = Settings(_env_file=None, app_env="local", google_cloud_project="p")
    assert isinstance(KnowledgeSearchFactory(local, CORPUS).build(), InMemoryKnowledgeSearch)

    built = {}

    def fake_from_settings(cls, corpus, project, location, engine):
        built.update(project=project, location=location, engine=engine)
        return InMemoryKnowledgeSearch(corpus)

    monkeypatch.setattr(
        AgentSearchKnowledgeSearch, "from_settings", classmethod(fake_from_settings)
    )
    configured = Settings(
        _env_file=None,
        app_env="local",
        google_cloud_project="p",
        agent_search_engine=ENGINE_ID,
    )
    KnowledgeSearchFactory(configured, CORPUS).build()
    assert built == {"project": "p", "location": "global", "engine": ENGINE_ID}

    in_tests = Settings(
        _env_file=None, app_env="test", google_cloud_project="p", agent_search_engine=ENGINE_ID
    )
    assert isinstance(KnowledgeSearchFactory(in_tests, CORPUS).build(), InMemoryKnowledgeSearch)
