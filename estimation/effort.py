# ANCHOR: effort
# PURPOSE: Рассчитывает трудоёмкость задачи по позициям и сохраняет операнды для расшифровки.
# DEPENDENCIES: catalog, storage, estimation/modes.py.
# CRITICAL [CODE-03, CODE-04]: Использовать принятые значения зависимостей и сохранять ручной ноль.

from collections.abc import Iterable
from decimal import Context, Decimal, ROUND_HALF_EVEN
from typing import Literal
from uuid import UUID

from .catalog import Catalog, RuleReference
from .modes import MODE_REGISTRY, ModeInputs
from .snapshot import SettingsSnapshot, SlotSnapshot, SnapshotRecord, TaskGroup, TaskSnapshot

ZERO = Decimal(0)
CALCULATION_CONTEXT = Context(prec=50, rounding=ROUND_HALF_EVEN)


class SlotEffort(SnapshotRecord):
    slot_id: str
    work_type_id: str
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


def total_effort(slots: Iterable[SlotEffort]) -> EffortTotals:
    by_work_type: dict[str, Decimal] = {}
    by_slot: dict[str, Decimal] = {}
    for slot in slots:
        by_work_type[slot.work_type_id] = by_work_type.get(slot.work_type_id, ZERO) + slot.effective_days
        by_slot[slot.slot_id] = by_slot.get(slot.slot_id, ZERO) + slot.effective_days
    return EffortTotals(days=sum(by_work_type.values(), ZERO), by_work_type=by_work_type, by_slot=by_slot)


class EffortRow(SnapshotRecord):
    task_id: UUID | None
    version_id: UUID | None
    group: TaskGroup | Literal["reserve"]
    position: int = 0
    description: str
    jira: str | None = None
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
    extra = task.group == TaskGroup.EXTRA
    results: dict[str, SlotEffort] = {}
    bases: dict[str, Decimal] = {}

    def calculate_work(work_id: str) -> Decimal:
        work = catalog.work_types[work_id]
        mode = "manual" if extra else work.mode
        basis = work.basis if mode != "manual" else None
        coefficient = coefficients[work.coefficient] if basis is not None else None
        slots = grouped[work_id]
        enabled_count = sum(slot.enabled for slot in slots)
        divisor = max(1, enabled_count) if mode in {"split_enabled", "all_slots_divide_by_enabled"} else None
        for slot in slots:
            given = inputs.get(slot.slot_id)
            entered = given.entered_days if given else ZERO
            override = given.manual_override if given else None
            calculated = modes[mode](ModeInputs(
                entered, bases[basis] if basis is not None else ZERO,
                coefficient if coefficient is not None else ZERO, slot.enabled, enabled_count,
            ))
            results[slot.slot_id] = SlotEffort(
                slot_id=slot.slot_id, work_type_id=work_id, rule=catalog.rule_reference(mode),
                acceptance_rule=catalog.rule_reference("effective_slot"), unit=catalog.units.effort,
                basis=basis, basis_days=bases[basis] if basis is not None else None,
                coefficient=coefficient, enabled=slot.enabled, divisor=divisor,
                entered_days=entered, manual_override=override, calculated_days=calculated,
                effective_days=calculated if override is None else override,
            )
        return sum((results[slot.slot_id].effective_days for slot in slots), ZERO)

    backend = calculate_work("backend")
    frontend = calculate_work("frontend")
    bases["development"] = backend + frontend
    bases["effective_frontend"] = frontend
    bases["backend_slot_1 + frontend_slot_1"] = (
        results["backend_slot_1"].effective_days + results["frontend_slot_1"].effective_days
    )
    bases["effective_specification"] = calculate_work("specification")
    for work_id in catalog.work_types:
        if work_id not in {"backend", "frontend", "specification", "management"}:
            calculate_work(work_id)
    bases["sum(other_effective_work_types)"] = sum((slot.effective_days for slot in results.values()), ZERO)
    calculate_work("management")
    slots = tuple(results[slot.slot_id] for slot in settings.slots)
    return EffortRow(task_id=task.id, version_id=task.version_id, group=task.group, position=task.position,
                     description=task.description, jira=task.jira, slots=slots, totals=total_effort(slots))
