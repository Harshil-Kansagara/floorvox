"""Creates (or updates) the Agent Search data store and search app for FloorVox's plant knowledge.

Safe to rerun: existing resources are kept, the documents are re-imported, and a section removed
from knowledge/ is deleted from the data store too. Needs the Discovery Engine API enabled and,
for the account running it, the Discovery Engine Admin role.

    uv run python -m scripts.setup_agent_search --check   # show what exists, change nothing
    uv run python -m scripts.setup_agent_search           # create / update

Then set AGENT_SEARCH_ENGINE in .env (and the deploy script) to the app ID it prints.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys

from google.api_core.client_options import ClientOptions
from google.api_core.exceptions import AlreadyExists, NotFound
from google.cloud import discoveryengine_v1 as de

from app.core.config import get_settings
from app.knowledge.corpus import KnowledgeCorpus
from app.models.knowledge import Passage

ENGINE_ID = "floorvox-knowledge-app"

# Structured documents: FloorVox owns the chunking (one passage per SOP section or past fix), so
# every search result maps to exactly one citable passage.
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
        "passage_id": {"type": "string", "retrievable": True},
        "doc_id": {"type": "string", "retrievable": True, "indexable": True},
        # A key property may not carry searchable/indexable annotations (Agent Search rule).
        "title": {"type": "string", "retrievable": True, "keyPropertyMapping": "title"},
        "heading": {"type": "string", "searchable": True, "retrievable": True},
        "text": {"type": "string", "searchable": True, "retrievable": True},
        "kind": {"type": "string", "indexable": True, "retrievable": True},
        "machine": {"type": "string", "indexable": True, "retrievable": True},
    },
}


def document(passage: Passage) -> de.Document:
    return de.Document(
        id=passage.search_id,
        json_data=json.dumps(
            {
                "passage_id": passage.id,
                "doc_id": passage.doc_id,
                "title": passage.title,
                "heading": passage.heading,
                "text": passage.text,
                "kind": passage.kind.value,
                "machine": passage.machine or "",
            }
        ),
    )


class AgentSearchSetup:
    def __init__(
        self, stores, engines, documents, collection: str, data_store_id: str, dry_run: bool
    ) -> None:
        self._stores = stores  # DataStoreServiceClient
        self._engines = engines  # EngineServiceClient
        self._documents = documents  # DocumentServiceClient
        self._collection = collection
        self._store_id = data_store_id
        self._dry_run = dry_run

    @classmethod
    def from_settings(
        cls, project: str, location: str, data_store_id: str, dry_run: bool
    ) -> AgentSearchSetup:
        endpoint = (
            "discoveryengine.googleapis.com"
            if location == "global"
            else f"{location}-discoveryengine.googleapis.com"
        )
        options = ClientOptions(api_endpoint=endpoint)
        return cls(
            de.DataStoreServiceClient(client_options=options),
            de.EngineServiceClient(client_options=options),
            de.DocumentServiceClient(client_options=options),
            f"projects/{project}/locations/{location}/collections/default_collection",
            data_store_id,
            dry_run,
        )

    @property
    def store_name(self) -> str:
        return f"{self._collection}/dataStores/{self._store_id}"

    def run(self, corpus: KnowledgeCorpus) -> None:
        self._data_store()
        self._import(corpus)
        self._engine()

    def _data_store(self) -> None:
        try:
            self._stores.get_data_store(name=self.store_name)
            print(f"  exists   data store {self._store_id}")
            return
        except NotFound:
            pass
        print(f"  create   data store {self._store_id}")
        if self._dry_run:
            return
        store = de.DataStore(
            display_name="FloorVox plant knowledge",
            industry_vertical=de.IndustryVertical.GENERIC,
            solution_types=[de.SolutionType.SOLUTION_TYPE_SEARCH],
            content_config=de.DataStore.ContentConfig.NO_CONTENT,
            starting_schema=de.Schema(json_schema=json.dumps(SCHEMA)),
        )
        operation = self._stores.create_data_store(
            parent=self._collection, data_store=store, data_store_id=self._store_id
        )
        operation.result(timeout=300)

    def _import(self, corpus: KnowledgeCorpus) -> None:
        """Adds or updates every passage, then deletes documents no longer in knowledge/.
        (Inline imports allow only INCREMENTAL mode, so the clean-up is done here.)"""
        passages = corpus.passages
        branch = f"{self.store_name}/branches/default_branch"
        print(f"  import   {len(passages)} passages (SOP sections and past fixes)")
        if self._dry_run:
            return
        request = de.ImportDocumentsRequest(
            parent=branch,
            inline_source=de.ImportDocumentsRequest.InlineSource(
                documents=[document(p) for p in passages]
            ),
            reconciliation_mode=de.ImportDocumentsRequest.ReconciliationMode.INCREMENTAL,
        )
        result = self._documents.import_documents(request=request).result(timeout=600)
        for error in result.error_samples[:5]:
            print(f"  error    {error.message}")
        current = {p.search_id for p in passages}
        for doc in self._documents.list_documents(parent=branch):
            if doc.name.rsplit("/", 1)[-1] not in current:
                print(f"  delete   {doc.name.rsplit('/', 1)[-1]} (no longer in knowledge/)")
                self._documents.delete_document(name=doc.name)

    def _engine(self) -> None:
        name = f"{self._collection}/engines/{ENGINE_ID}"
        try:
            self._engines.get_engine(name=name)
            print(f"  exists   search app {ENGINE_ID}")
            return
        except NotFound:
            pass
        print(f"  create   search app {ENGINE_ID}")
        if self._dry_run:
            return
        engine = de.Engine(
            display_name="FloorVox plant knowledge",
            solution_type=de.SolutionType.SOLUTION_TYPE_SEARCH,
            industry_vertical=de.IndustryVertical.GENERIC,
            data_store_ids=[self._store_id],
            search_engine_config=de.Engine.SearchEngineConfig(
                search_tier=de.SearchTier.SEARCH_TIER_STANDARD
            ),
        )
        with contextlib.suppress(AlreadyExists):  # created by a parallel run
            self._engines.create_engine(
                parent=self._collection, engine=engine, engine_id=ENGINE_ID
            ).result(timeout=300)


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up Agent Search for FloorVox")
    parser.add_argument("--check", action="store_true", help="report only, change nothing")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    s = get_settings()
    if not s.google_cloud_project:
        sys.exit("Set GOOGLE_CLOUD_PROJECT in .env first.")
    print(f"Agent Search setup  [{'check only' if args.check else 'apply'}]\n")
    setup = AgentSearchSetup.from_settings(
        s.google_cloud_project, s.agent_search_location, s.agent_search_data_store, args.check
    )
    setup.run(KnowledgeCorpus.from_folder())
    if not args.check:
        print(
            f"\nDone. Set AGENT_SEARCH_ENGINE={ENGINE_ID} in .env. Indexing takes a few minutes;"
            "\nthen run: uv run python -m scripts.knowledge_eval"
        )


if __name__ == "__main__":
    main()
