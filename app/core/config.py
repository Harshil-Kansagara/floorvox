"""Application settings.

Loaded from environment variables. Locally they come from `.env`; on Cloud Run they are set as
service environment variables (secrets via Secret Manager), so no `.env` file is deployed.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    """Typed, validated configuration for the whole service."""
    
    model_config = SettingsConfigDict(my_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    app_env: str = "local"
    port: int = 8080
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    live_model: str = ""
    text_model: str = ""
    firestore_database: str = "(default)"
    
    @property
    def is_cloud(self) -> bool:
        return self.app_env == "cloud"
    
@lru_cache
def get_settings() -> Settings:
    """Single shared Settings instance (also used as a FastAPI dependency)."""
    return Settings()