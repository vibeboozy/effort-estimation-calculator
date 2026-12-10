# ANCHOR: catalog
# PURPOSE: Загружает и проверяет каталог закреплённой версии расчётной модели.
# DEPENDENCIES: calculation-models/, реестр режимов в estimation/modes.py.
# CRITICAL [SEC-01]: При загрузке проверять режимы, уникальность ID и ссылки справочников.
# DONT [SEC-01]: Исполнять текст формул из каталога.

import json
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, PositiveInt, StrictBool, ValidationError, model_validator
from pydantic.alias_generators import to_camel

from .modes import MODEL_VERSION, MODE_REGISTRY, PREVIOUS_MODEL_VERSION
from .types import Count, Fraction, Identifier, Margin, NonNegative, Scope

_CATALOG_DIR = Path(__file__).resolve().parents[1] / "calculation-models"
CATALOG_FILES = {
    version: _CATALOG_DIR / f"{version}.json"
    for version in (PREVIOUS_MODEL_VERSION, MODEL_VERSION)
}


class CatalogError(ValueError):
    pass


def pointer(*parts: str) -> str:
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


class CatalogRecord(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", frozen=True)


class Units(CatalogRecord):
    effort: Literal["person_day"]
    hours_per_day: PositiveInt
    capacity_days_per_month: PositiveInt
    forecast_days_per_month: PositiveInt
    currency: Literal["RUB"]
    percent_scale: Literal[1]


class Coefficient(CatalogRecord):
    label: Identifier
    value: NonNegative


class Slot(CatalogRecord):
    id: Identifier
    profile: Identifier
    enabled: StrictBool


class WorkType(CatalogRecord):
    label: Identifier
    mode: Identifier
    basis: Literal[
        "development", "effective_frontend", "effective_specification",
        "backend_slot_1 + frontend_slot_1", "sum(other_effective_work_types)",
    ] | None
    coefficient: Identifier | None
    slots: tuple[Slot, ...]


class Rate(CatalogRecord):
    grade: Identifier
    rub_per_hour: NonNegative


class TeamMember(CatalogRecord):
    fte: NonNegative
    utilization: Fraction


class ScopeDefaults(CatalogRecord):
    include_extras_in_schedule: StrictBool
    releases: Count
    warranty_years: Count
    sla_years: Count
    team: Mapping[Identifier, TeamMember]


class ForecastMember(CatalogRecord):
    utilization: Fraction
    parallel_share: Fraction


class CommercialDefaults(CatalogRecord):
    margins: tuple[Margin, Margin]
    vat_project_labor: Fraction
    vat_expenses: Fraction
    vat_version: Fraction
    vat_legacy_stage: Fraction


class RuleReference(CatalogRecord):
    model_version: Identifier
    rule_id: Identifier
    json_pointer: Identifier


class Catalog(CatalogRecord):
    model_version: Identifier
    units: Units
    coefficients: Mapping[Identifier, Coefficient]
    work_types: Mapping[Identifier, WorkType]
    rate_card: Mapping[Identifier, Rate]
    scopes: Mapping[Scope, ScopeDefaults]
    checklist: Mapping[Identifier, tuple[Identifier, ...]]
    additional_work_suggestions: tuple[Identifier, ...]
    forecast_team: Mapping[Identifier, ForecastMember]
    commercial: CommercialDefaults
    version_labels: tuple[Identifier, ...]
    checklist_statuses: tuple[Identifier | None, ...]
    rules: Mapping[Identifier, Identifier]

    def rule_reference(self, rule_id: str) -> RuleReference:
        if rule_id not in self.rules:
            raise KeyError(rule_id)
        return RuleReference(
            modelVersion=self.model_version, ruleId=rule_id, jsonPointer=pointer("rules", rule_id),
        )

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        modes = MODE_REGISTRY.get(self.model_version)
        if modes is None:
            raise ValueError(f"/modelVersion: unsupported version {self.model_version!r}")

        slot_owners: dict[str, str] = {}
        for work_id, work in self.work_types.items():
            path = pointer("workTypes", work_id)
            if work.mode not in modes:
                raise ValueError(f"{path}/mode: unregistered mode {work.mode!r}")
            if work.mode not in self.rules:
                raise ValueError(f"{path}/mode: missing {pointer('rules', work.mode)}")
            if work.mode == "manual":
                if work.basis is not None or work.coefficient is not None:
                    raise ValueError(f"{path}: manual mode requires a null basis and coefficient")
            elif work.basis is None or work.coefficient not in self.coefficients:
                raise ValueError(f"{path}: automatic mode requires a basis and a known coefficient {work.coefficient!r}")
            if not work.slots:
                raise ValueError(f"{path}/slots: expected at least one slot")
            for index, slot in enumerate(work.slots):
                if slot.id in slot_owners:
                    raise ValueError(f"{path}/slots/{index}/id: duplicate slot ID {slot.id!r}")
                if slot.profile not in self.rate_card:
                    raise ValueError(f"{path}/slots/{index}/profile: unknown profile {slot.profile!r}")
                slot_owners[slot.id] = work_id

        for slot_id, owner in (("backend_slot_1", "backend"), ("frontend_slot_1", "frontend"),
                               ("management_slot_4", "management")):
            if slot_owners.get(slot_id) != owner:
                raise ValueError(f"{pointer('workTypes', owner, 'slots')}: missing required slot {slot_id!r}")
        for work_id in ("manual_qa", "specification"):
            if work_id not in self.work_types:
                raise ValueError(f"/workTypes: missing required work type {work_id!r}")
        for key in ("risk", "manual_qa", "management", "warranty", "sla"):
            if key not in self.coefficients:
                raise ValueError(f"/coefficients: missing required coefficient {key!r}")

        if set(self.scopes) != set(Scope):
            raise ValueError("/scopes: expected defaults for all scopes")
        for scope, defaults in self.scopes.items():
            validate_keys(pointer("scopes", scope, "team"), set(defaults.team), set(self.work_types))
        validate_keys("/forecastTeam", set(self.forecast_team), set(self.work_types) - {"management"})
        for name, values in (("versionLabels", self.version_labels), ("checklistStatuses", self.checklist_statuses)):
            if not values or len(set(values)) != len(values):
                raise ValueError(f"/{name}: expected non-empty unique labels")
        return self


def validate_keys(path: str, actual: set[str], expected: set[str]) -> None:
    if actual != expected:
        raise ValueError(f"{path}: missing {sorted(expected - actual)}, unknown {sorted(actual - expected)}")


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise CatalogError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def reject_constant(token: str) -> None:
    raise CatalogError(f"invalid JSON number {token}")


def load_catalog(model_version: str = MODEL_VERSION, *, path: Path | None = None) -> Catalog:
    if model_version not in CATALOG_FILES:
        raise CatalogError(f"unsupported model version {model_version!r}")
    source = CATALOG_FILES[model_version] if path is None else path
    try:
        data = json.loads(source.read_text(encoding="utf-8"), parse_float=Decimal,
                          object_pairs_hook=unique_object, parse_constant=reject_constant)
        catalog = Catalog.model_validate(data)
        if catalog.model_version != model_version:
            raise CatalogError(f"/modelVersion: expected {model_version!r}, got {catalog.model_version!r}")
    except (OSError, ValueError) as error:
        if isinstance(error, ValidationError):
            details = "; ".join(
                f"{pointer(*(str(part) for part in item['loc'])) or '/'}: {item['msg']}"
                for item in error.errors(include_input=False, include_context=False, include_url=False)
            )
        else:
            details = str(error)
        raise CatalogError(f"{source}: {details}") from error
    return catalog
