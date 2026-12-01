from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# Always read the .env at the repo root, whichever folder the command is run from.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

class Settings(BaseSettings):
    """Typed, validated configuration for the whole service."""
    
    model_config = SettingsConfigDict(my_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")
    
    app_env: str = "local"
    port: int = 8080
    google_cloud_project: str = ""
    log_level: str = "INFO"
    google_cloud_location: str = "asia-south1"
    live_model: str = "gemini-3.8-live"
    text_model: str = "gemini-3.8-flash"
    text_model_location: str = "global"
    firestore_database: str = "floorvox-db"
    
    @property
    def is_cloud(self) -> bool:
        return self.app_env == "cloud"
    
@lru_cache
def get_settings() -> Settings:
    """Single shared Settings instance (also used as a FastAPI dependency)."""
    return Settings()