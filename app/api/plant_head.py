from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.agents.plant_head_remote import PlantHeadAgentError, RemotePlantHeadAgent
from app.models.plant_head import PlantHeadAnswer, PlantHeadQuestion, PlantHeadStatus


class PlantHeadController:
    def __init__(self, agent: RemotePlantHeadAgent) -> None:
        self._agent = agent
        self.router = APIRouter(prefix="/api/plant-head", tags=["plant head"])
        self.router.add_api_route("/status", self.status, methods=["GET"])
        self.router.add_api_route("/ask", self.ask, methods=["POST"])

    def status(self) -> PlantHeadStatus:
        return PlantHeadStatus(available=self._agent.available, location=self._agent.location)

    async def ask(self, request: PlantHeadQuestion) -> PlantHeadAnswer:
        if not self._agent.available:
            raise HTTPException(503, "The plant head's agent is not deployed for this instance.")
        try:
            return await self._agent.ask(request.question.strip())
        except PlantHeadAgentError as error:
            raise HTTPException(502, str(error)) from error
