from fastapi import APIRouter

from app.models.policy import PlantRules


class PlantRulesController:
    """GET /api/plant/rules. Rules are set per deployment (PLANT_* settings), not from the UI."""

    def __init__(self, rules: PlantRules) -> None:
        self._rules = rules
        self.router = APIRouter(prefix="/api/plant", tags=["plant"])
        self.router.add_api_route("/rules", self.rules, methods=["GET"])

    def rules(self) -> PlantRules:
        return self._rules