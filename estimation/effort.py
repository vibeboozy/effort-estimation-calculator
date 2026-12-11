# ANCHOR: effort
# PURPOSE: Рассчитывает трудоёмкость задачи по позициям и сохраняет операнды для расшифровки.
# DEPENDENCIES: catalog, storage, estimation/modes.py.
# CRITICAL [CODE-03, CODE-04]: Использовать принятые значения зависимостей и сохранять ручной ноль.

from collections.abc import Iterable
from decimal import Context, Decimal, ROUND_HALF_EVEN
from typing import Literal
from uuid import UUID

from pydantic import Field

from .catalog import Catalog, RuleReference
from .modes import MODE_REGISTRY, ModeInputs
from .snapshot import SettingsSnapshot, SlotSnapshot, SnapshotRecord, TaskGroup, TaskSlotSnapshot, TaskSnapshot

ZERO = Decimal(0)
CALCULATION_CONTEXT = Context(prec=50, rounding=ROUND_HALF_EVEN)


class SlotEffort(SnapshotRecord):
    slot_id: str
    work_type_id: str
    profile_id: str
    custom: bool = False
    auto_calculate: bool = False
    project_default: bool = False
    rule: RuleReference
    acceptance_rule: RuleReference
    unit: str
    basis: str | None = None
    basis_days: Decimal | None = None
    coefficient: Decimal | None = None
    enabled: bool
    divisor: int | None = None
    entered_days: Decimal = ZERO
    manual_override: Decimal | None = None
    calculated_days: Decimal
    effective_days: Decimal


class EffortTotals(SnapshotRecord):
    days: Decimal
    by_work_type: dict[str, Decimal]
    by_slot: dict[str, Decimal]
    by_slot_profile: dict[tuple[str, str, str], Decimal] = Field(default_factory=dict, exclude=True)


def total_effort(slots: Iterable[SlotEffort]) -> EffortTotals:
    by_work_type: dict[str, Decimal] = {}
    by_slot: dict[str, Decimal] = {}
    by_slot_profile: dict[tuple[str, str, str], Decimal] = {}
    for slot in slots:
        by_work_type[slot.work_type_id] = by_work_type.get(slot.work_type_id, ZERO) + slot.effective_days
        by_slot[slot.slot_id] = by_slot.get(slot.slot_id, ZERO) + slot.effective_days
        key = (slot.work_type_id, slot.slot_id, slot.profile_id)
        by_slot_profile[key] = by_slot_profile.get(key, ZERO) + slot.effective_days
    return EffortTotals(days=sum(by_work_type.values(), ZERO), by_work_type=by_work_type, by_slot=by_slot,
                        by_slot_profile=by_slot_profile)


class EffortRow(SnapshotRecord):
    task_id: UUID | None
    version_id: UUID | None
    group: TaskGroup | Literal["reserve"]
    position: int = 0
    description: str
    jira: str | None = None
    explicit_positions: bool = False
    slots: tuple[SlotEffort, ...]
    totals: EffortTotals


def slots_by_work_type(settings: SettingsSnapshot) -> dict[str, list[SlotSnapshot]]:
    grouped: dict[str, list[SlotSnapshot]] = {}
    for slot in settings.slots:
        grouped.setdefault(slot.work_type_id, []).append(slot)
    return grouped


def calculate_task(task: TaskSnapshot, settings: SettingsSnapshot, catalog: Catalog) -> EffortRow:
    grouped = slots_by_work_type(settings)
    coefficients = {item.coefficient_id: item.value for item in settings.coefficients}
    inputs = {slot.slot_id: slot for slot in task.slots}
    modes = MODE_REGISTRY[catalog.model_version]
    manual = task.group != TaskGroup.FUNCTIONAL
    results: dict[str, SlotEffort] = {}
    bases: dict[str, Decimal] = {}
    selected_by_work: dict[str, list[TaskSlotSnapshot]] = {}
    configured = {slot.slot_id: slot for slot in settings.slots}
    for given in task.slots:
        if task.explicit_positions or given.work_type_id is not None:
            work_id = given.work_type_id or configured[given.slot_id].work_type_id
            selected_by_work.setdefault(work_id, []).append(given)

    def calculate_work(work_id: str) -> Decimal:
        work = catalog.work_types[work_id]
        mode = "manual" if manual else work.mode
        basis = work.basis if mode != "manual" else None
        coefficient = coefficients[work.coefficient] if basis is not None else None
        selected = selected_by_work.get(work_id, ())
        project_auto = work_id not in settings.disabled_auto_work_types
        if task.explicit_positions and mode == "all_slots_divide_by_enabled":
            mode = "split_enabled"
            basis = "development_leads"
        slots = grouped[work_id]
        if task.explicit_positions:
            defaults = {}
            if project_auto and not selected and basis is not None and coefficient and bases[basis]:
                for slot in slots:
                    if slot.enabled:
                        defaults.setdefault(slot.profile_id, slot)
            slots = tuple(defaults.values())
        enabled_count = 0
        if project_auto:
            enabled_count = sum(slot.enabled for slot in slots) + sum(slot.auto_calculate for slot in selected)
        divisor = max(1, enabled_count) if mode == "split_enabled" else None
        if mode == "all_slots_divide_by_enabled":
            divisor = enabled_count or None
        for slot in slots:
            given = inputs.get(slot.slot_id)
            entered = given.entered_days if given else ZERO
            override = given.manual_override if given else None
            enabled = slot.enabled and project_auto
            calculated = modes[mode](ModeInputs(
                entered, bases[basis] if basis is not None else ZERO,
                coefficient if coefficient is not None else ZERO, enabled, enabled_count,
            ))
            results[slot.slot_id] = SlotEffort(
                slot_id=slot.slot_id, work_type_id=work_id,
                profile_id=(given.profile_id if given else None) or slot.profile_id, rule=catalog.rule_reference(mode),
                acceptance_rule=catalog.rule_reference("effective_slot"), unit=catalog.units.effort,
                basis=basis, basis_days=bases[basis] if basis is not None else None,
                coefficient=coefficient, enabled=enabled, divisor=divisor, project_default=task.explicit_positions,
                entered_days=entered, manual_override=override, calculated_days=calculated,
                effective_days=calculated if override is None else override,
            )
        for given in selected:
            profile = given.profile_id or configured[given.slot_id].profile_id
            automatic = task.explicit_positions and given.auto_calculate and basis is not None
            calculated = given.entered_days
            if automatic:
                calculated = modes[mode](ModeInputs(
                    given.entered_days, bases[basis], coefficient, project_auto, enabled_count,
                ))
            results[given.slot_id] = SlotEffort(
                slot_id=given.slot_id, work_type_id=work_id, profile_id=profile,
                custom=given.work_type_id is not None, auto_calculate=given.auto_calculate,
                rule=catalog.rule_reference(mode if automatic else "manual"),
                acceptance_rule=catalog.rule_reference("effective_slot"), unit=catalog.units.effort,
                basis=basis if automatic else None, basis_days=bases[basis] if automatic else None,
                coefficient=coefficient if automatic else None, divisor=divisor if automatic else None,
                enabled=automatic and project_auto, entered_days=given.entered_days, manual_override=given.manual_override,
                calculated_days=calculated,
                effective_days=calculated if given.manual_override is None else given.manual_override,
            )
        return sum((results[slot.slot_id].effective_days for slot in (*slots, *selected)), ZERO)

    backend = calculate_work("backend")
    frontend = calculate_work("frontend")
    bases["development"] = backend + frontend
    bases["effective_frontend"] = frontend
    if task.explicit_positions:
        leads = {rate.profile_id for rate in settings.rates if rate.grade.casefold() == "lead"}
        bases["development_leads"] = sum((slot.effective_days for slot in results.values()
                                         if slot.profile_id in leads), ZERO)
    else:
        bases["backend_slot_1 + frontend_slot_1"] = (
            results["backend_slot_1"].effective_days + results["frontend_slot_1"].effective_days
        )
    bases["effective_specification"] = calculate_work("specification")
    for work_id in catalog.work_types:
        if work_id not in {"backend", "frontend", "specification", "management"}:
            calculate_work(work_id)
    bases["sum(other_effective_work_types)"] = sum((slot.effective_days for slot in results.values()), ZERO)
    calculate_work("management")
    slots = tuple(results.values()) if task.explicit_positions else (
        tuple(results[slot.slot_id] for slot in settings.slots) + tuple(slot for slot in results.values() if slot.custom)
    )
    return EffortRow(task_id=task.id, version_id=task.version_id, group=task.group, position=task.position,
                     description=task.description, jira=task.jira, explicit_positions=task.explicit_positions,
                     slots=slots, totals=total_effort(slots))
