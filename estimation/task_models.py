# MODULE: api
# PURPOSE: Описывает команды изменения задач, позиций и ручных замен.
# DEPENDENCIES: project_models.py, storage, Pydantic.
# CRITICAL [CODE-02, DB-02]: Принимать дни десятичными строками и различать ручной ноль и null.

from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import StrictBool, StringConstraints, model_validator

from .project_models import DecimalString, Name, RevisionCommand
from .snapshot import SnapshotRecord, TaskGroup
from .types import NonNegative

Days = Annotated[NonNegative, DecimalString]
Description = Annotated[str, StringConstraints(max_length=4000, pattern=r"^[^\x00]*$")]


class SlotInput(SnapshotRecord):
    entered_days: Days
    manual_override: Days | None = None
    profile_id: Name | None = None
    work_type_id: Name | None = None
    auto_calculate: StrictBool | None = None


class CreateTask(RevisionCommand):
    version_id: UUID | None = None
    group: TaskGroup = TaskGroup.FUNCTIONAL
    description: Description = ""
    jira: Name | None = None
    slots: dict[Name, SlotInput] = {}
    explicit_positions: StrictBool | None = None


class EditTask(RevisionCommand):
    version_id: UUID | None = None
    group: TaskGroup | None = None
    description: Description | None = None
    jira: Name | None = None
    slots: dict[Name, SlotInput] | None = None
    delete_slots: set[Name] | None = None

    @model_validator(mode="after")
    def require_changes(self) -> Self:
        fields = self.model_fields_set - {"expected_revision"}
        if not fields or any(getattr(self, field) is None for field in fields - {"version_id", "jira"}):
            raise ValueError("provide task changes; null is allowed for versionId and jira")
        return self


class MoveTask(RevisionCommand):
    direction: Literal["up", "down"]


class EditOverride(RevisionCommand):
    manual_override: Days | None


class OverrideResult(SnapshotRecord):
    revision: int
    slot_id: str
    manual_override: Decimal | None
    calculated_days: Decimal
    effective_days: Decimal
