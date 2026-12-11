# MODULE: api
# PURPOSE: Описывает контракты проектов, настроек, команд и расходов и проверяет входные значения.
# DEPENDENCIES: storage, Pydantic.
# CRITICAL [CODE-02, DB-06]: Принимать дробные значения строками и требовать ревизию для изменений проекта.

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BeforeValidator, Field, StrictBool, StringConstraints, model_validator

from .snapshot import CalendarExceptionSnapshot, DeliverySnapshot, SettingsSnapshot, SnapshotRecord, Weekday
from .types import Count, Fraction, Margin, NonNegative

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]


def require_decimal_string(value: Any) -> Any:
    if not isinstance(value, str):
        raise ValueError("use a decimal string")
    return value


DecimalString = BeforeValidator(require_decimal_string, json_schema_input_type=str)


class ProjectSummary(SnapshotRecord):
    id: UUID
    name: str
    archived: bool
    revision: Count
    model_version: str
    updated_at: datetime
    margins: tuple[Margin, Margin]
    effort_days: Decimal | None
    price_with_vat: Decimal | None
    prices_with_vat: tuple[Decimal | None, Decimal | None] = (None, None)


class WorkTypeOption(SnapshotRecord):
    label: str
    basis: str | None
    coefficient: str | None
    automatic: bool


class SelectedPosition(SnapshotRecord):
    work_type_id: str
    profile_id: str
    tasks: Count
    automatic_tasks: Count


class ProjectDetail(ProjectSummary):
    versions: tuple[DeliverySnapshot, ...]
    settings: SettingsSnapshot
    work_types: dict[str, WorkTypeOption]
    coefficient_labels: dict[str, str]
    version_labels: tuple[str, ...]
    selected_positions: tuple[SelectedPosition, ...]


class CreateProject(SnapshotRecord):
    name: Name


class RevisionCommand(SnapshotRecord):
    expected_revision: Count


class DuplicateProject(RevisionCommand):
    name: Name | None = None


class EditableFields(RevisionCommand):
    @model_validator(mode="after")
    def require_changes(self) -> Self:
        fields = self.model_fields_set - {"expected_revision"}
        if not fields:
            raise ValueError("provide at least one field to update")
        if any(getattr(self, field) is None for field in fields - {"reserve_version_id"}):
            raise ValueError("null is only allowed for reserveVersionId")
        return self


class EditNameAndArchive(EditableFields):
    name: Name | None = None
    archived: StrictBool | None = None


class AddDelivery(RevisionCommand):
    name: Name


class SlotEdit(SnapshotRecord):
    profile_id: Name
    enabled: StrictBool


class EditSettings(EditableFields):
    reserve_version_id: UUID | None = None
    margins: tuple[Annotated[Margin, DecimalString], Annotated[Margin, DecimalString]] | None = None
    vat_project_labor: Annotated[Fraction, DecimalString] | None = None
    vat_expenses: Annotated[Fraction, DecimalString] | None = None
    vat_version: Annotated[Fraction, DecimalString] | None = None
    slots: dict[Name, SlotEdit] | None = None
    disabled_auto_work_types: set[Name] | None = None
    automatic_profiles: dict[Name, set[Name]] | None = None
    coefficients: dict[Name, Annotated[NonNegative, DecimalString]] | None = None
    working_weekdays: Annotated[tuple[Weekday, ...], Field(max_length=7)] | None = None
    calendar_exceptions: tuple[CalendarExceptionSnapshot, ...] | None = None

    @model_validator(mode="after")
    def unique_calendar_entries(self) -> Self:
        if self.working_weekdays and len(set(self.working_weekdays)) != len(self.working_weekdays):
            raise ValueError("working weekdays must be unique")
        days = [entry.day for entry in self.calendar_exceptions or ()]
        if len(set(days)) != len(days):
            raise ValueError("calendar exception dates must be unique")
        return self


class DirectionEdit(SnapshotRecord):
    @model_validator(mode="after")
    def require_values(self) -> Self:
        if not self.model_fields_set or any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("provide at least one value and omit unchanged fields")
        return self


class TeamMemberEdit(DirectionEdit):
    fte: Annotated[NonNegative, DecimalString] | None = None
    utilization: Annotated[Fraction, DecimalString] | None = None


class ForecastDirectionEdit(DirectionEdit):
    utilization: Annotated[Fraction, DecimalString] | None = None
    parallel_share: Annotated[Fraction, DecimalString] | None = None


class EditTeam(EditableFields):
    start_date: date | None = None
    include_extras_in_schedule: StrictBool | None = None
    releases: Count | None = None
    warranty_years: Count | None = None
    sla_years: Count | None = None
    members: Annotated[dict[Name, TeamMemberEdit], Field(min_length=1)] | None = None


class EditForecast(RevisionCommand):
    directions: Annotated[dict[Name, ForecastDirectionEdit], Field(min_length=1)]


ExpenseText = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]
ExpenseAmount = Annotated[NonNegative, DecimalString]


class CreateExpense(RevisionCommand):
    subject: Name
    owner: ExpenseText = ""
    quantity: ExpenseAmount
    unit_cost: ExpenseAmount
    comment: ExpenseText = ""


class EditExpense(EditableFields):
    subject: Name | None = None
    owner: ExpenseText | None = None
    quantity: ExpenseAmount | None = None
    unit_cost: ExpenseAmount | None = None
    comment: ExpenseText | None = None


class RevisionConflictResponse(SnapshotRecord):
    code: str = "revision_conflict"
    expected_revision: Count
    current_revision: Count
