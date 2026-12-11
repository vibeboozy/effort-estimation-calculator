# ANCHOR: plan
# PURPOSE: Рассчитывает ресурсную мощность, сроки и даты для выбранной области.
# DEPENDENCIES: catalog, effort, storage.
# CRITICAL [CODE-06, CODE-07]: Округлять вход по направлениям и отсчитывать рабочие дни после старта.

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Literal

from .catalog import Catalog, RuleReference
from .effort import CALCULATION_CONTEXT, EffortTotals
from .snapshot import CalendarExceptionSnapshot, SettingsSnapshot, SnapshotRecord, TeamMemberSnapshot, TeamPlanSnapshot


class PlanDirection(TeamMemberSnapshot):
    work_days: Decimal
    duration_input_days: Decimal
    share: Decimal | None
    capacity: Decimal
    duration: Decimal | None
    active_slots: int


class Finish(SnapshotRecord):
    start_date: date
    finish_date: date | None = None
    working_days: int | None = None
    calendar_days: int | None = None
    reason: Literal["missing_resource", "calendar_exhausted"] | None = None


class Schedule(SnapshotRecord):
    plan: TeamPlanSnapshot
    directions: tuple[PlanDirection, ...]
    duration: Decimal | None
    limiting_work_types: tuple[str, ...]
    missing_resources: tuple[str, ...]
    total_fte: Decimal
    occupied_fte: Decimal
    working_weekdays: tuple[int, ...]
    calendar_exceptions: tuple[CalendarExceptionSnapshot, ...]
    capacity_days_per_month: int
    from_calculation_date: Finish
    from_plan_start: Finish
    rules: dict[str, RuleReference]


@dataclass(frozen=True)
class WorkingCalendar:
    weekdays: frozenset[int]
    added: tuple[int, ...]
    removed: tuple[int, ...]

    @classmethod
    def from_settings(cls, settings: SettingsSnapshot) -> "WorkingCalendar":
        weekdays = frozenset(settings.working_weekdays)
        added, removed = [], []
        for entry in settings.calendar_exceptions:
            normally_working = entry.day.isoweekday() in weekdays
            if entry.is_working != normally_working:
                (added if entry.is_working else removed).append(entry.day.toordinal())
        return cls(weekdays, tuple(sorted(added)), tuple(sorted(removed)))

    def finish(self, start: date, duration: Decimal | None) -> Finish:
        if duration is None:
            return Finish(start_date=start, reason="missing_resource")
        if duration < 1:
            return Finish(start_date=start, finish_date=start, working_days=0, calendar_days=0)

        first = start.toordinal()
        last = date.max.toordinal()
        if duration >= last - first + 1:
            return Finish(start_date=start, reason="calendar_exhausted")
        target = int(duration)
        offset = bisect_right(self.added, first) - bisect_right(self.removed, first)

        def working_days(end: int) -> int:
            weeks, remainder = divmod(end - first, 7)
            regular = weeks * len(self.weekdays) + sum(
                (start.weekday() + step) % 7 + 1 in self.weekdays for step in range(1, remainder + 1)
            )
            return regular + bisect_right(self.added, end) - bisect_right(self.removed, end) - offset

        if working_days(last) < target:
            return Finish(start_date=start, reason="calendar_exhausted")
        low, high = first + 1, last
        while low < high:
            middle = (low + high) // 2
            if working_days(middle) < target:
                low = middle + 1
            else:
                high = middle
        return Finish(start_date=start, finish_date=date.fromordinal(low), working_days=target,
                      calendar_days=low - first)


def calculate_schedule(totals: EffortTotals, plan: TeamPlanSnapshot, settings: SettingsSnapshot,
                       catalog: Catalog, calculation_date: date) -> Schedule:
    active = Counter(work for work, _ in {
        (work_id, profile_id) for (work_id, _, profile_id), days in totals.by_slot_profile.items() if days
    })
    calendar = WorkingCalendar.from_settings(settings)
    month = catalog.units.capacity_days_per_month
    directions = []
    with localcontext(CALCULATION_CONTEXT) as context:
        for member in plan.team:
            days = totals.by_work_type.get(member.work_type_id, Decimal(0))
            # Keep two decimal places even when the magnitude exceeds the arithmetic precision.
            with localcontext(context) as rounding:
                rounding.prec = max(rounding.prec, days.adjusted() + 4)
                duration_input = days.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            resource = member.fte * member.utilization
            duration = Decimal(0)
            if days:
                duration = duration_input / resource if resource else None
            directions.append(PlanDirection(
                **member.model_dump(), work_days=days, duration_input_days=duration_input,
                share=days / totals.days if totals.days else None,
                capacity=resource * month if days else Decimal(0), duration=duration,
                active_slots=active[member.work_type_id],
            ))
        missing = tuple(row.work_type_id for row in directions if row.duration is None)
        duration = None if missing else max((row.duration for row in directions if row.duration is not None),
                                            default=Decimal(0))
        limiting = tuple(row.work_type_id for row in directions
                         if duration is not None and row.duration == duration)
        return Schedule(
            plan=plan, directions=tuple(directions), duration=duration, limiting_work_types=limiting,
            missing_resources=missing, total_fte=sum((row.fte for row in directions), Decimal(0)),
            occupied_fte=sum((row.fte for row in directions if row.work_days), Decimal(0)),
            working_weekdays=settings.working_weekdays, calendar_exceptions=settings.calendar_exceptions,
            capacity_days_per_month=month, from_calculation_date=calendar.finish(calculation_date, duration),
            from_plan_start=calendar.finish(plan.start_date, duration),
            rules={key: catalog.rule_reference(key) for key in ("capacity", "duration", "share", "project_duration", "finish")},
        )
