from __future__ import annotations

import statistics
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.actions.ledger import ActionLedger
from app.incidents.desk import IncidentDesk
from app.models.actions import Action, ActionKind, ActionStatus
from app.models.incidents import IncidentStatus
from app.models.reports import DefectCount, Outcomes, ShiftFigures

DEFAULT_PLANT_TZ = ZoneInfo("Asia/Kolkata")
SHIFTS = (("A", time(6)), ("B", time(14, 30)), ("C", time(23)))
HISTORY = 500


def current_shift(now: datetime, tz: ZoneInfo = DEFAULT_PLANT_TZ) -> tuple[str, datetime, datetime]:
    """The shift that contains `now` at the plant: its name, start and end (aware datetimes)."""
    local = now.astimezone(tz)
    starts = sorted(
        (datetime.combine(day, start, tzinfo=tz), name)
        for day in (
            local.date() - timedelta(days=1),
            local.date(),
            local.date() + timedelta(days=1),
        )
        for name, start in SHIFTS
    )
    index = max(i for i, (start, _) in enumerate(starts) if start <= local)
    (start, name), (end, _) = starts[index], starts[index + 1]
    label = f"{name} ({start:%H:%M}-{end:%H:%M})"
    return label, start, end


class PlantFigures:
    def __init__(
        self, ledger: ActionLedger, incidents: IncidentDesk, tz: ZoneInfo = DEFAULT_PLANT_TZ
    ) -> None:
        self._ledger = ledger
        self._incidents = incidents
        self.tz = tz

    async def shift(self, now: datetime) -> ShiftFigures:
        label, start, end = current_shift(now, self.tz)
        actions = [
            a
            for a in await self._ledger.recent(HISTORY)
            if a.decided_at and start <= a.decided_at < end
        ]
        done = [a for a in actions if a.status == ActionStatus.COMMITTED]
        figures = ShiftFigures(shift=label, start=start, end=end)

        by_defect: dict[str, DefectCount] = {}
        for a in _kind(done, ActionKind.REJECTION):
            entry = by_defect.setdefault(
                a.reason, DefectCount(defect=a.reason, pieces=0, reports=0)
            )
            entry.pieces += a.quantity or 0
            entry.reports += 1
        figures.rejections = sorted(by_defect.values(), key=lambda d: -d.pieces)
        figures.rejected_pieces = sum(d.pieces for d in figures.rejections)
        holds = _kind(done, ActionKind.HOLD)
        figures.holds = len(holds)
        figures.pieces_held = sum(a.quantity or 0 for a in holds)
        figures.releases = len(_kind(done, ActionKind.RELEASE))
        figures.purchases = [
            f"{a.quantity:g} x {a.title.split(': ', 1)[-1]}"
            for a in _kind(actions, ActionKind.PURCHASE)
            if a.status in (ActionStatus.COMMITTED, ActionStatus.NEEDS_APPROVAL)
        ]
        figures.waiting_approval = sum(a.status == ActionStatus.NEEDS_APPROVAL for a in actions)
        figures.undone = sum(a.status == ActionStatus.UNDONE for a in actions)

        incidents = await self._incidents.recent(HISTORY)
        figures.incidents_opened = sum(_within(i.opened_at, start, end) for i in incidents)
        closed = [
            i
            for i in incidents
            if i.status == IncidentStatus.CLOSED and _within(i.closed_at, start, end)
        ]
        figures.incidents_closed = len(closed)
        figures.still_open = [
            f"{i.id}, {i.machine}, {i.defect}" for i in incidents if i.status.open
        ]
        for incident in closed:
            passed = [f for f in incident.fixes if f.result and f.result.passed]
            if passed:
                figures.fixes_verified.append(f"{passed[-1].description} ({incident.machine})")
        figures.fixes_failed = sum(
            t.status == IncidentStatus.REOPENED and _within(t.at, start, end)
            for i in incidents
            for t in i.timeline
        )
        return figures

    async def outcomes(self, now: datetime, days: int = 7) -> Outcomes:
        since = now - timedelta(days=days)
        incidents = [i for i in await self._incidents.recent(HISTORY) if i.opened_at >= since]
        closed = [i for i in incidents if i.status == IncidentStatus.CLOSED and i.closed_at]
        tried = [i for i in closed if i.fixes]
        holds = [
            a
            for a in await self._ledger.recent(HISTORY)
            if a.kind == ActionKind.HOLD
            and a.status == ActionStatus.COMMITTED
            and a.decided_at
            and a.decided_at >= since
        ]
        return Outcomes(
            since=since,
            incidents_closed=len(closed),
            incidents_open=sum(i.status.open for i in incidents),
            first_time_fix_rate=(
                sum(len([f for f in i.fixes if f.result]) == 1 for i in tried) / len(tried)
                if tried
                else None
            ),
            median_minutes_to_close=(
                round(
                    statistics.median(
                        (i.closed_at - i.opened_at).total_seconds() / 60 for i in closed
                    ),
                    1,
                )
                if closed
                else None
            ),
            pieces_contained=sum(a.quantity or 0 for a in holds),
            reopened=sum(i.reopen_count > 0 for i in incidents),
            escalated=sum(i.escalated for i in incidents),
        )


def _kind(actions: list[Action], kind: ActionKind) -> list[Action]:
    return [a for a in actions if a.kind == kind]


def _within(at: datetime | None, start: datetime, end: datetime) -> bool:
    return at is not None and start <= at < end  # aware datetimes compare across zones
