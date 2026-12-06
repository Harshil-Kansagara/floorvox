from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import APIRouter

from app.models.reports import Outcomes, ShiftSummary
from app.reports.figures import PlantFigures, current_shift
from app.reports.shift_summary import ShiftSummaryService


class ReportsController:
    def __init__(
        self,
        figures: PlantFigures,
        summaries: ShiftSummaryService,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._figures = figures
        self._summaries = summaries
        self._now = clock
        self.router = APIRouter(prefix="/api/reports", tags=["reports"])
        self.router.add_api_route("/shift", self.shift, methods=["POST"])
        self.router.add_api_route("/outcomes", self.outcomes, methods=["GET"])
        self.router.add_api_route("/current-shift", self.current_shift, methods=["GET"])

    async def shift(self) -> ShiftSummary:
        """Writes the summary of the current shift (a Gemini call, so POST)."""
        return await self._summaries.summary()

    def current_shift(self) -> dict:
        label, start, end = current_shift(self._now(), self._figures.tz)
        return {"label": label, "name": label[0], "start": start, "end": end}

    async def outcomes(self, days: int = 7) -> Outcomes:
        return await self._figures.outcomes(self._now(), days)
