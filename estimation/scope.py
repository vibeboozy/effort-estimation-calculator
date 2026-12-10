# ANCHOR: scope
# PURPOSE: Отбирает строки оценки и определяет объём сметы и плана.
# DEPENDENCIES: effort, reserve, storage.
# CRITICAL [CODE-06]: Отбирать готовую строку резерва и учитывать общие работы один раз.

from datetime import date
from decimal import localcontext
from typing import Literal
from uuid import UUID

from .budget import Budget
from .catalog import Catalog, RuleReference
from .effort import CALCULATION_CONTEXT, EffortRow, EffortTotals, calculate_task, total_effort
from .forecast import Forecast
from .plan import Schedule
from .reserve import calculate_reserve
from .snapshot import ProjectSnapshot, SnapshotRecord, TaskGroup
from .types import Scope


Diagnostic = Literal["budget_missing_rate", "schedule_missing_resource", "schedule_calendar_exhausted",
                     "forecast_missing_resource"]


class Estimate(SnapshotRecord):
    revision: int
    model_version: str
    scope: Scope
    version_id: UUID | None
    date: date
    labor_rule: RuleReference
    rows: tuple[EffortRow, ...]
    totals: EffortTotals
    project_totals: EffortTotals
    schedule_totals: EffortTotals
    include_extras_in_schedule: bool
    schedule: Schedule | None = None
    forecast: Forecast | None = None
    budget: Budget | None = None
    diagnostics: tuple[Diagnostic, ...] = ()


def in_scope(row: EffortRow, scope: Scope, version_id: UUID | None) -> bool:
    return (scope == Scope.PROJECT or row.version_id == version_id
            or (scope == Scope.VERSION_WITH_SHARED and row.version_id is None))


def calculate_estimate(snapshot: ProjectSnapshot, catalog: Catalog, scope: Scope,
                       version_id: UUID | None, calculation_date: date, include_extras: bool) -> Estimate:
    if snapshot.model_version != catalog.model_version:
        raise ValueError("project and catalog model versions differ")
    with localcontext(CALCULATION_CONTEXT):
        tasks = tuple(calculate_task(task, snapshot.settings, catalog) for task in snapshot.tasks)
        all_rows = (*tasks, calculate_reserve(tasks, snapshot.settings, catalog))
        rows = tuple(row for row in all_rows if in_scope(row, scope, version_id))
        schedule_rows = (row for row in rows if include_extras or row.group != TaskGroup.EXTRA)
        return Estimate(
            revision=snapshot.revision, model_version=catalog.model_version, scope=scope,
            version_id=version_id, date=calculation_date, labor_rule=catalog.rule_reference("labor_days"),
            rows=rows, totals=total_effort(slot for row in rows for slot in row.slots),
            project_totals=total_effort(slot for row in all_rows for slot in row.slots),
            schedule_totals=total_effort(slot for row in schedule_rows for slot in row.slots),
            include_extras_in_schedule=include_extras,
        )
