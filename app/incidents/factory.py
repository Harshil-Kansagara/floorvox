from app.core.config import Settings
from app.incidents.repository import FirestoreIncidentRepository, InMemoryIncidentRepository, IncidentRepository


class IncidentRepositoryFactory:
    """Same rule as the action log: Firestore when a project is configured."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def build(self) -> IncidentRepository:
        s = self._settings
        if s.google_cloud_project and s.app_env != "test":
            return FirestoreIncidentRepository.from_settings(
                s.google_cloud_project, s.firestore_database
            )
        if s.is_cloud:
            raise RuntimeError("GOOGLE_CLOUD_PROJECT must be set on Cloud Run for incidents.")
        return InMemoryIncidentRepository()