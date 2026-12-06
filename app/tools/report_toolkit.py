from app.reports.shift_summary import ShiftSummaryService

class ReportToolkit:
    def __init__(self, summaries: ShiftSummaryService) -> None:
        self._summaries = summaries

    def tools(self) -> list:
        return [self.shift_summary]

    async def shift_summary(self) -> dict:
        """The summary of the current shift so far: rejections, holds, releases, incidents
        and fixes, in English and Gujarati. Use it for "shift ka summary", "aaj kya hua",
        "શિફ્ટનો સારાંશ" or a handover.
        """
        summary = await self._summaries.summary(written=False)  # instant; you word it
        return {
            "shift": summary.figures.shift,
            "english": summary.english,
            "gujarati": summary.gujarati,
            "instruction": "Say the gujarati text to a Gujarati speaker and the english text to "
            "anyone else (in Hinglish if they speak Hindi), keeping every number, ID and name "
            "exactly as written. Add nothing. The console shows both versions.",
        }
