# MODULE: catalog
# PURPOSE: Регистрирует обработчики способов расчёта и распределения дней по позициям.
# DEPENDENCIES: Decimal.
# CRITICAL [CODE-04]: Сохранять отдельные правила распределения и минимальный делитель.

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType


@dataclass(frozen=True)
class ModeInputs:
    entered_days: Decimal
    basis: Decimal
    coefficient: Decimal
    enabled: bool
    enabled_count: int


def manual(inputs: ModeInputs) -> Decimal:
    return inputs.entered_days


def split_enabled(inputs: ModeInputs) -> Decimal:
    return full_per_enabled(inputs) / max(1, inputs.enabled_count)


def full_per_enabled(inputs: ModeInputs) -> Decimal:
    return inputs.basis * inputs.coefficient if inputs.enabled else Decimal(0)


def all_slots_divide_by_enabled(inputs: ModeInputs) -> Decimal:
    return inputs.basis * inputs.coefficient / inputs.enabled_count if inputs.enabled_count else Decimal(0)


PREVIOUS_MODEL_VERSION = "2026-27.v3.web.1"
MODEL_VERSION = "2026-27.v3.web.3"
_MODES = MappingProxyType({
    "manual": manual,
    "split_enabled": split_enabled,
    "full_per_enabled": full_per_enabled,
    "all_slots_divide_by_enabled": all_slots_divide_by_enabled,
})
MODE_REGISTRY: Mapping[str, Mapping[str, Callable[[ModeInputs], Decimal]]] = MappingProxyType({
    PREVIOUS_MODEL_VERSION: _MODES,
    "2026-27.v3.web.2": _MODES,
    MODEL_VERSION: _MODES,
})
