from app.actions.ledger import ActionLedger, FirestoreActionLedger, InMemoryActionLedger
from app.core.config import Settings


class ActionLedgerFactory:
    """Firestore whenever a Google Cloud project is configured; in memory for tests."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def build(self) -> ActionLedger:
        s = self._settings
        if s.google_cloud_project and s.app_env != "test":
            return FirestoreActionLedger.from_settings(s.google_cloud_project, s.firestore_database)
        if s.is_cloud:
            raise RuntimeError("GOOGLE_CLOUD_PROJECT must be set on Cloud Run for the action log.")
        return InMemoryActionLedger()