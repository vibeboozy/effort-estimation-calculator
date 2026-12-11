# ANCHOR: storage
# PURPOSE: Описывает снимок входных данных проекта и копирует настройки из шаблона.
# DEPENDENCIES: catalog задаёт начальные настройки, схема PostgreSQL задаёт формат хранения.
# CRITICAL [DB-01]: Версия модели, UUID поставки и ревизия проекта — отдельные поля.
# DO [DB-02]: Сохранять различие между ручным нулём и отсутствием ручной замены.

from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from .catalog import Catalog
from .types import Count, Fraction, Identifier, Margin, NonNegative, Scope


class SnapshotRecord(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", frozen=True)


class DeliverySnapshot(SnapshotRecord):
    id: UUID
    name: Identifier
    archived: bool = False


class TaskGroup(StrEnum):
    PRELIMINARY = "preliminary"
    FUNCTIONAL = "functional"
    EXTRA = "extra"


class TaskSlotSnapshot(SnapshotRecord):
    slot_id: Identifier
    entered_days: NonNegative
    manual_override: NonNegative | None = None
    profile_id: Identifier | None = None
    work_type_id: Identifier | None = None
    auto_calculate: bool = False


class TaskSnapshot(SnapshotRecord):
    id: UUID
    version_id: UUID | None = None
    group: TaskGroup
    position: Count
    description: str
    jira: str | None = None
    explicit_positions: bool = False
    slots: tuple[TaskSlotSnapshot, ...] = ()


class RateSnapshot(SnapshotRecord):
    profile_id: Identifier
    grade: Identifier
    amount: NonNegative | None
    currency: Literal["RUB"]
    unit: Literal["hour"]


class SlotSnapshot(SnapshotRecord):
    slot_id: Identifier
    work_type_id: Identifier
    profile_id: Identifier
    position: Count
    enabled: bool


class CoefficientSnapshot(SnapshotRecord):
    coefficient_id: Identifier
    value: NonNegative


class CalendarExceptionSnapshot(SnapshotRecord):
    day: date
    is_working: bool


Weekday = Literal[1, 2, 3, 4, 5, 6, 7]


class SettingsSnapshot(SnapshotRecord):
    reserve_version_id: UUID | None = None
    margins: tuple[Margin, Margin]
    vat_project_labor: Fraction
    vat_expenses: Fraction
    vat_version: Fraction
    rates: tuple[RateSnapshot, ...]
    slots: tuple[SlotSnapshot, ...]
    coefficients: tuple[CoefficientSnapshot, ...]
    working_weekdays: tuple[Weekday, ...] = (1, 2, 3, 4, 5)
    calendar_exceptions: tuple[CalendarExceptionSnapshot, ...] = ()
    disabled_auto_work_types: tuple[Identifier, ...] = ()

    @classmethod
    def from_catalog(cls, catalog: Catalog, *, reserve_version_id: UUID | None = None) -> "SettingsSnapshot":
        commercial = catalog.commercial
        return cls(
            reserve_version_id=reserve_version_id,
            margins=commercial.margins,
            vat_project_labor=commercial.vat_project_labor,
            vat_expenses=commercial.vat_expenses,
            vat_version=commercial.vat_version,
            rates=tuple(
                RateSnapshot(profile_id=key, grade=rate.grade, amount=rate.rub_per_hour,
                             currency=catalog.units.currency, unit="hour")
                for key, rate in catalog.rate_card.items()
            ),
            slots=tuple(
                SlotSnapshot(slot_id=slot.id, work_type_id=work_id, profile_id=slot.profile,
                             position=index, enabled=slot.enabled and work.mode == "manual")
                for work_id, work in catalog.work_types.items()
                for index, slot in enumerate(work.slots)
            ),
            coefficients=tuple(
                CoefficientSnapshot(coefficient_id=key, value=coefficient.value)
                for key, coefficient in catalog.coefficients.items()
            ),
            disabled_auto_work_types=tuple(key for key, work in catalog.work_types.items() if work.mode != "manual"),
        )


class TeamMemberSnapshot(SnapshotRecord):
    work_type_id: Identifier
    fte: NonNegative
    utilization: Fraction


class TeamPlanSnapshot(SnapshotRecord):
    id: UUID | None = None  # Catalog defaults have no stored plan until the first edit.
    scope: Scope
    version_id: UUID | None = None
    start_date: date
    include_extras_in_schedule: bool
    releases: Count
    warranty_years: Count
    sla_years: Count
    team: tuple[TeamMemberSnapshot, ...]


class ForecastSnapshot(SnapshotRecord):
    work_type_id: Identifier
    utilization: Fraction
    parallel_share: Fraction


class ExpenseSnapshot(SnapshotRecord):
    id: UUID
    subject: str
    owner: str
    quantity: NonNegative
    unit_cost: NonNegative
    comment: str = ""


class ChecklistAnswerSnapshot(SnapshotRecord):
    group_id: Identifier
    item_index: Count
    status: Identifier | None = None  # The catalog uses null for an unreviewed item.
    comment: str = ""


class ProjectSnapshot(SnapshotRecord):
    id: UUID
    name: Identifier
    archived: bool = False
    revision: Count
    model_version: Identifier
    settings: SettingsSnapshot
    versions: tuple[DeliverySnapshot, ...] = ()
    tasks: tuple[TaskSnapshot, ...] = ()
    team_plans: tuple[TeamPlanSnapshot, ...] = ()
    forecast: tuple[ForecastSnapshot, ...] = ()
    expenses: tuple[ExpenseSnapshot, ...] = ()
    checklist: tuple[ChecklistAnswerSnapshot, ...] = ()
