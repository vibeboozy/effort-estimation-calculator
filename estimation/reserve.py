# ANCHOR: reserve
# PURPOSE: Формирует проектный резерв основных работ по позициям.
# DEPENDENCIES: catalog, effort, storage.
# CRITICAL [CODE-05]: Использовать принятые дни основных работ до отбора поставки.

from decimal import Decimal

from .catalog import Catalog
from .effort import ZERO, EffortRow, SlotEffort, total_effort
from .modes import MODE_REGISTRY, ModeInputs
from .snapshot import SettingsSnapshot, TaskGroup


def calculate_reserve(rows: tuple[EffortRow, ...], settings: SettingsSnapshot, catalog: Catalog) -> EffortRow:
    legacy = tuple(row for row in rows if row.group == TaskGroup.FUNCTIONAL and not row.explicit_positions)
    base = total_effort(slot for row in legacy for slot in row.slots)
    selected = total_effort(slot for row in rows if row.group == TaskGroup.FUNCTIONAL and row.explicit_positions
                            for slot in row.slots)
    coefficients = {item.coefficient_id: item.value for item in settings.coefficients}
    slots: list[SlotEffort] = []
    risk = coefficients["risk"]

    def record(slot_id: str, work_id: str, profile_id: str, enabled: bool,
               rule: str, basis: str, days: Decimal, coefficient: Decimal,
               calculated: Decimal, divisor: int | None = None) -> None:
        reference = catalog.rule_reference(rule)
        slots.append(SlotEffort(
            slot_id=slot_id, work_type_id=work_id, profile_id=profile_id, rule=reference,
            acceptance_rule=reference, unit=catalog.units.effort, enabled=enabled,
            basis=basis, basis_days=days, coefficient=coefficient, divisor=divisor,
            calculated_days=calculated, effective_days=calculated,
        ))

    configured = {slot.slot_id: slot for slot in settings.slots}
    proportional = {key: days for key, days in base.by_slot_profile.items()
                    if key[1] != "management_slot_4" and (key[0] != "manual_qa" or key[1] not in configured)}

    if legacy:
        # Retain workbook-specific QA and management reserve for template-based tasks.
        qa_slots = [slot for slot in settings.slots if slot.work_type_id == "manual_qa"]
        qa_enabled = "manual_qa" not in settings.disabled_auto_work_types
        qa_count = sum(slot.enabled for slot in qa_slots) if qa_enabled else 0
        split = MODE_REGISTRY[catalog.model_version]["split_enabled"]
        development_risk = (base.by_work_type.get("backend", ZERO) + base.by_work_type.get("frontend", ZERO)) * risk
        coefficient = coefficients["manual_qa"]
        for slot in qa_slots:
            enabled = slot.enabled and qa_enabled
            calculated = split(ModeInputs(ZERO, development_risk, coefficient, enabled, qa_count))
            record(slot.slot_id, slot.work_type_id, slot.profile_id, enabled,
                   "risk_manual_qa_slot", "development_risk", development_risk,
                   coefficient, calculated, max(1, qa_count))

        management = configured["management_slot_4"]
        non_management = sum((days * risk for (work_id, _, _), days in proportional.items()
                              if work_id != "management"), ZERO) + sum((slot.effective_days for slot in slots), ZERO)
        coefficient = coefficients["management"]
        enabled = management.enabled and "management" not in settings.disabled_auto_work_types
        calculated = non_management * coefficient / 2 if enabled else ZERO
        record(management.slot_id, management.work_type_id, management.profile_id, enabled,
               "risk_management_slot_4", "non_management_risk", non_management,
               coefficient, calculated, 2)

    for key, days in selected.by_slot_profile.items():
        if days:
            proportional[key] = proportional.get(key, ZERO) + days
    for (work_id, slot_id, profile_id), days in proportional.items():
        slot = configured.get(slot_id)
        record(slot_id, work_id, profile_id, slot.enabled if slot else False,
               "risk_slot", "main_slot_days", days, risk, days * risk)
    positions = {slot.slot_id: index for index, slot in enumerate(settings.slots)}
    ordered = tuple(sorted(slots, key=lambda slot: positions.get(slot.slot_id, len(positions))))
    return EffortRow(task_id=None, version_id=settings.reserve_version_id, group="reserve",
                     description="Резерв", slots=ordered, totals=total_effort(ordered))
