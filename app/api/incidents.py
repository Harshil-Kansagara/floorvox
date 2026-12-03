from fastapi import APIRouter, HTTPException

from app.incidents.desk import IncidentDesk
from app.models.incidents import Incident


class IncidentsController:
    """GET /api/incidents (newest first) and GET /api/incidents/{id}."""

    def __init__(self, incidents: IncidentDesk) -> None:
        self._incidents = incidents
        self.router = APIRouter(prefix="/api/incidents", tags=["incidents"])
        self.router.add_api_route("", self.recent, methods=["GET"])
        self.router.add_api_route("/{incident_id}", self.get, methods=["GET"])

    async def recent(self, limit: int = 20) -> list[Incident]:
        return await self._incidents.recent(min(limit, 100))

    async def get(self, incident_id: str) -> Incident:
        incident = await self._incidents.get(incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"No incident {incident_id}.")
        return incident