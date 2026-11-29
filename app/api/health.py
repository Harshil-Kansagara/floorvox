from fastapi import APIRouter

from app.core.config import Settings
from app.models.health_status import HealthStatus

class HealthController:
    """Exposes GET /api/health."""
    
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.router = APIRouter(prefix="/api", tags=["health"])
        self.router.add_api_route("/health", self.health, methods=["GET"])
        
    def health(self) -> HealthStatus:
        return HealthStatus(status="ok", service="floorvox", env=self._settings.app_env)