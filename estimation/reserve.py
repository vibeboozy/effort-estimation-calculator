# ANCHOR: reserve
# PURPOSE: Формирует проектный резерв основных работ по позициям.
# DEPENDENCIES: catalog, effort, storage.
# CRITICAL [CODE-05]: Использовать принятые дни основных работ до отбора поставки.

from decimal import Decimal

from .catalog import Catalog
from .effort import ZERO, EffortRow, SlotEffort, total_effort
from .modes import MODE_REGISTRY, ModeInputs
from .snapshot import SettingsSnapshot, SlotSnapshot, TaskGroup


def calculate_reserve(rows: tuple[EffortRow, ...], settings: SettingsSnapshot, catalog: Catalog) -> EffortRow:
    base = total_effort(slot for row in rows if row.group != TaskGroup.EXTRA for slot in row.slots)
    coefficients = {item.coefficient_id: item.value for item in settings.coefficients}
    slots: dict[str, SlotEffort] = {}
    qa_count = sum(slot.enabled for slot in settings.slots if slot.work_type_id == "manual_qa")
    split = MODE_REGISTRY[catalog.model_version]["split_enabled"]

    def record(slot: SlotSnapshot, rule: str, basis: str, days: Decimal, coefficient: Decimal,
               calculated: Decimal, divisor: int | None = None) -> None:
        reference = catalog.rule_reference(rule)
        slots[slot.slot_id] = SlotEffort(
            slot_id=slot.slot_id, work_type_id=slot.work_type_id, rule=reference,
            acceptance_rule=reference, unit=catalog.units.effort, enabled=slot.enabled,
            basis=basis, basis_days=days, coefficient=coefficient, divisor=divisor,
            calculated_days=calculated, effective_days=calculated,
        )

    for slot in settings.slots:
        if slot.work_type_id == "manual_qa" or slot.slot_id == "management_slot_4":
            continue
        days = base.by_slot.get(slot.slot_id, ZERO)
        record(slot, "risk_slot", "main_slot_days", days, coefficients["risk"], days * coefficients["risk"])

    development_risk = sum((slot.effective_days for slot in slots.values()
                            if slot.work_type_id in {"backend", "frontend"}), ZERO)
    for slot in settings.slots:
        if slot.work_type_id == "manual_qa":
            coefficient = coefficients["manual_qa"]
            calculated = split(ModeInputs(ZERO, development_risk, coefficient, slot.enabled, qa_count))
            record(slot, "risk_manual_qa_slot", "development_risk", development_risk,
                   coefficient, calculated, max(1, qa_count))

    management = next(slot for slot in settings.slots if slot.slot_id == "management_slot_4")
    non_management = sum((slot.effective_days for slot in slots.values() if slot.work_type_id != "management"), ZERO)
    coefficient = coefficients["management"]
    calculated = non_management * coefficient / 2 if management.enabled else ZERO
    record(management, "risk_management_slot_4", "non_management_risk", non_management,
           coefficient, calculated, 2)
    ordered = tuple(slots[slot.slot_id] for slot in settings.slots)
    return EffortRow(task_id=None, version_id=settings.reserve_version_id, group="reserve",
                     description="Резерв", slots=ordered, totals=total_effort(ordered))
