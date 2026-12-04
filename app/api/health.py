from fastapi import APIRouter

from app.core.config import Settings
from app.erp.gateway import ErpGateway
from app.models.erp import ErpStatus
from app.models.health_status import HealthStatus

class HealthController:
    """Exposes GET /api/health and GET /api/health/erp."""

    def __init__(self, settings: Settings, erp: ErpGateway) -> None:
        self._settings = settings
        self._erp = erp
        self.router = APIRouter(prefix="/api", tags=["health"])
        self.router.add_api_route("/health", self.health, methods=["GET"])
        self.router.add_api_route("/health/erp", self.erp, methods=["GET"])

    def health(self) -> HealthStatus:
        return HealthStatus(
            status="ok",
            service="floorvox",
            env=self._settings.app_env,
            debug=self._settings.debug_report,
        )

    async def erp(self) -> ErpStatus:
        """Live check that the ERP answers with FloorVox's own API user."""
        return await self._erp.status()