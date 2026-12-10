# ANCHOR: forecast
# PURPOSE: Рассчитывает три сценария срока по общепроектному объёму и команде.
# DEPENDENCIES: catalog, effort, storage.
# CRITICAL [CODE-07]: Усреднять доли всех 15 неуправленческих направлений и делить итог на 21 для месяцев.

from decimal import Decimal, localcontext
from typing import Literal

from .catalog import Catalog, RuleReference
from .effort import CALCULATION_CONTEXT, EffortTotals
from .snapshot import ForecastSnapshot, SnapshotRecord, TeamPlanSnapshot


class ForecastDirection(ForecastSnapshot):
    fte: Decimal
    work_days: Decimal
    available_hours_per_day: Decimal
    days: Decimal | None
    non_parallel_days: Decimal | None


class Scenario(SnapshotRecord):
    days: Decimal
    months: Decimal


class Forecast(SnapshotRecord):
    directions: tuple[ForecastDirection, ...]
    average_parallel_share: Decimal
    missing_resources: tuple[str, ...]
    hours_per_day: int
    days_per_month: int
    scenarios: dict[Literal["sequential", "mixed", "parallel"], Scenario | None]
    rules: dict[str, RuleReference]


def calculate_forecast(totals: EffortTotals, project_plan: TeamPlanSnapshot,
                       settings: tuple[ForecastSnapshot, ...], catalog: Catalog) -> Forecast:
    team = {member.work_type_id: member for member in project_plan.team}
    hours = catalog.units.hours_per_day
    month = catalog.units.forecast_days_per_month
    directions = []
    with localcontext(CALCULATION_CONTEXT):
        for member in settings:
            key = member.work_type_id
            fte = team[key].fte
            work_days = totals.by_work_type.get(key, Decimal(0))
            available_hours = fte * hours * member.utilization
            days = Decimal(0)
            if work_days:
                days = work_days * hours / available_hours if available_hours else None
            directions.append(ForecastDirection(
                **member.model_dump(), fte=fte, work_days=work_days, available_hours_per_day=available_hours,
                days=days, non_parallel_days=None if days is None else days * (1 - member.parallel_share),
            ))
        average = sum(row.parallel_share for row in directions) / len(directions)
        missing = tuple(row.work_type_id for row in directions if row.days is None)
        scenarios = dict.fromkeys(("sequential", "mixed", "parallel"))
        if not missing:
            durations = [row.days for row in directions if row.days is not None]
            sequential, parallel = sum(durations, Decimal(0)), max(durations, default=Decimal(0))
            mixed = sequential - average * (sequential - parallel)
            scenarios = {key: Scenario(days=value, months=value / month)
                         for key, value in (("sequential", sequential), ("mixed", mixed), ("parallel", parallel))}
        return Forecast(
            directions=tuple(directions), average_parallel_share=average, missing_resources=missing,
            hours_per_day=hours, days_per_month=month, scenarios=scenarios,
            rules={key: catalog.rule_reference(key) for key in
                   ("forecast_days", "non_parallel_days", "sequential", "mixed", "parallel", "forecast_months")},
        )
