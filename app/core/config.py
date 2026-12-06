from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.models.policy import PlantRules

# Always read the .env at the repo root, whichever folder the command is run from.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

class Settings(BaseSettings):
    """Typed, validated configuration for the whole service."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    port: int = 8080
    google_cloud_project: str = ""
    log_level: str = "INFO"
    firestore_database: str = "floorvox-db"
    
    live_model: str = "gemini-3.8-live"
    live_model_location: str = "asia-south1"
    text_model: str = "gemini-3.8-flash"
    text_model_location: str = "global"

    # Voice behaviour. Comma-separated BCP-47 codes hint the transcriber; empty=auto.
    live_languages: str = "hi-IN,gu-IN,en-IN"
    # Silence the model waits for before treating speech as finished. 800 ms waits through the
    # pause supervisors make before a correction ("40... nahi, 45"); 500 ms answered that pause in
    # 10 of 10 runs and lost the correction.
    live_vad_silence_ms: int = 800
    live_vad_end_sensitivity: str = "HIGH"  # HIGH ends turns sooner, LOW waits longer
    live_voice: str = ""  # optional prebuilt voice name; empty uses the model default

    # ERPNext. Locally from .env; on Cloud Run the key and secret come from Secret Manager.
    erpnext_url: str = ""
    erpnext_api_key: SecretStr = SecretStr("")
    erpnext_api_secret: SecretStr = SecretStr("")
    erpnext_company: str = ""  # empty = the site's first company

    # Plant knowledge. Agent Search is used when an engine (search app) is set.
    agent_search_location: str = "global"
    agent_search_data_store: str = "floorvox-knowledge"
    agent_search_engine: str = ""  # e.g. floorvox-knowledge-app; empty = in-memory search

    # Plant head's agent in Gemini Enterprise (scripts/plant_head_agent.py)
    plant_head_agent_location: str = "asia-south1"  # Agent Runtime region
    plant_head_agent_bucket: str = ""  
    plant_head_agent_resource: str = "" 
    gemini_enterprise_app_id: str = "" 
    gemini_enterprise_location: str = "global"

    # Plant rules. Each plant sets its own; the defaults are the demo plant's.
    plant_reject_rate_limit: float = Field(0.05, gt=0, lt=1)  # above this, propose a hold
    plant_approval_limit_inr: float = Field(5_000.0, ge=0)  # purchases above need the plant lead
    plant_undo_window_s: int = Field(120, ge=0)  # how long a committed action can be undone
    plant_min_trial_pieces: int = Field(10, ge=1)  # smallest trial that can verify a fix
    # The plant's time zone, for times read to the supervisor and shift boundaries. Not the
    # server's: Cloud Run runs in UTC whatever the plant's location.
    plant_timezone: str = "Asia/Kolkata"

    @field_validator("plant_timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}; use an IANA name") from exc
        return value

    @property
    def plant_tz(self) -> ZoneInfo:
        return ZoneInfo(self.plant_timezone)

    @property
    def debug_report(self) -> bool:
        """The downloadable debug report exists only on a developer's machine."""
        return self.app_env == "local"

    @property
    def plant_rules(self) -> PlantRules:
        return PlantRules(
            reject_rate_hold_threshold=self.plant_reject_rate_limit,
            purchase_approval_limit_inr=self.plant_approval_limit_inr,
            undo_window_s=self.plant_undo_window_s,
            min_trial_pieces=self.plant_min_trial_pieces,
        )

    @property
    def is_cloud(self) -> bool:
        return self.app_env == "cloud"
    
    @property
    def live_language_codes(self) -> list[str]:
        return [code.strip() for code in self.live_languages.split(",") if code.strip()]
    
@lru_cache
def get_settings() -> Settings:
    return Settings()
