from __future__ import annotations

import asyncio
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, datetime

from app.core.config import Settings
from app.models.reports import ShiftFigures, ShiftSummary, ShiftTexts
from app.reports.figures import PlantFigures

logger = logging.getLogger("floorvox.reports")

WRITE_TIMEOUT_S = 25.0  # console only; live runs took 9.6 s and over 12 s

PROMPT = """You write the end-of-shift summary for a CNC machine shop in Gujarat.
Write two versions of the same summary from the figures below:
- english: for the plant head, 3 to 5 short sentences.
- gujarati: for the floor, in Gujarati script, 3 to 5 short sentences. Keep machine IDs, batch
  numbers, incident IDs and defect names as written (CNC-3, B-217, INC-..., chatter marks).
Use only these figures. Do not add numbers, causes, advice or anything not listed. Lead with
what still needs attention (open incidents, approvals waiting). If a list is empty, leave it out.
The shift may still be running: say "so far" ("ab tak" / "અત્યાર સુધી"), never that it ended.

Figures (JSON):
{figures}
"""

class ShiftWriter(ABC):
    @abstractmethod
    async def write(self, figures: ShiftFigures) -> ShiftTexts: ...


class GeminiShiftWriter(ShiftWriter):
    def __init__(self, client, model: str) -> None:
        self._client = client  # google.genai.Client
        self._model = model

    @classmethod
    def from_settings(cls, settings: Settings) -> GeminiShiftWriter:
        from google import genai

        client = genai.Client(
            enterprise=True,
            project=settings.google_cloud_project,
            location=settings.text_model_location,
        )
        return cls(client, settings.text_model)

    async def write(self, figures: ShiftFigures) -> ShiftTexts:
        from google.genai import types

        response = await asyncio.wait_for(
            self._client.aio.models.generate_content(
                model=self._model,
                contents=PROMPT.format(figures=figures.model_dump_json(indent=1)),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ShiftTexts,
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                ),
            ),
            timeout=WRITE_TIMEOUT_S,
        )
        return response.parsed or ShiftTexts.model_validate_json(response.text or "{}")


class TemplateShiftWriter(ShiftWriter):
    """Fixed sentences: used without Gemini, and whenever Gemini's numbers do not check out."""

    async def write(self, f: ShiftFigures) -> ShiftTexts:
        defects = ", ".join(f"{d.pieces:g} {d.defect}" for d in f.rejections) or "none"
        en = [f"Shift {f.shift} so far: {f.rejected_pieces:g} pieces rejected ({defects})."]
        gu = [f"શિફ્ટ {f.shift} અત્યાર સુધી: {f.rejected_pieces:g} પીસ રિજેક્ટ ({defects})."]
        if f.still_open:
            en.append(f"Still open: {'; '.join(f.still_open)}.")
            gu.append(f"હજી ખુલ્લા: {'; '.join(f.still_open)}.")
        if f.waiting_approval:
            en.append(f"{f.waiting_approval} purchase request(s) wait for the plant head.")
            gu.append(f"{f.waiting_approval} ખરીદી વિનંતી plant head ની મંજૂરી માટે બાકી છે.")
        en.append(
            f"{f.holds} hold(s) ({f.pieces_held:g} pieces quarantined), {f.releases} release(s); "
            f"incidents opened {f.incidents_opened}, closed {f.incidents_closed}."
        )
        gu.append(
            f"{f.holds} હોલ્ડ ({f.pieces_held:g} પીસ quarantine), {f.releases} રિલીઝ; "
            f"ઇન્સિડન્ટ {f.incidents_opened} ખુલ્યા, {f.incidents_closed} બંધ થયા."
        )
        if f.fixes_verified:
            en.append(f"Fixes that passed their trial: {'; '.join(f.fixes_verified)}.")
            gu.append(f"ટ્રાયલમાં પાસ થયેલા ફિક્સ: {'; '.join(f.fixes_verified)}.")
        return ShiftTexts(english=" ".join(en), gujarati=" ".join(gu))


class ShiftSummaryService:
    def __init__(
        self,
        figures: PlantFigures,
        writer: ShiftWriter,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._figures = figures
        self._writer = writer
        self._template = TemplateShiftWriter()
        self._now = clock
        self._cached: tuple[str, ShiftSummary] | None = None

    async def summary(self, written: bool = True) -> ShiftSummary:
        """The current shift's summary. written=False gives the template at once: the voice
        agent words it in the supervisor's language itself, so it does not wait for a second
        model. Gemini's text is kept while the figures stay the same."""
        figures = await self._figures.shift(self._now())
        if not written:
            return await self._from_template(figures)
        key = figures.model_dump_json()
        if self._cached and self._cached[0] == key:
            return self._cached[1]
        summary = await self._written(figures)
        if summary.written_by == "gemini":
            self._cached = (key, summary)
        return summary

    async def _from_template(self, figures: ShiftFigures) -> ShiftSummary:
        texts = await self._template.write(figures)
        return ShiftSummary(
            figures=figures, english=texts.english, gujarati=texts.gujarati, written_by="template"
        )

    async def _written(self, figures: ShiftFigures) -> ShiftSummary:
        try:
            texts = await self._writer.write(figures)
            unknown = numbers_not_in(figures, texts.english + " " + texts.gujarati)
            if not unknown:
                return ShiftSummary(
                    figures=figures,
                    english=texts.english,
                    gujarati=texts.gujarati,
                    written_by="gemini"
                    if not isinstance(self._writer, TemplateShiftWriter)
                    else "template",
                )
            logger.warning(
                "shift summary numbers not in figures", extra={"fields": {"numbers": unknown}}
            )
        except Exception:
            logger.warning("shift summary writer failed", exc_info=True)
        return await self._from_template(figures)


_DIGITS = str.maketrans("૦૧૨૩૪૫૬૭૮૯०१२३४५६७८९", "01234567890123456789")


def numbers_not_in(figures: ShiftFigures, text: str) -> list[str]:
    """Numbers in the text that the figures do not contain (Gujarati and Hindi digits too)."""
    allowed = set(re.findall(r"\d+(?:\.\d+)?", figures.model_dump_json()))
    allowed |= {n.rstrip("0").rstrip(".") for n in allowed if "." in n}
    found = re.findall(r"\d+(?:\.\d+)?", text.translate(_DIGITS))
    return sorted({n for n in found if n not in allowed})
