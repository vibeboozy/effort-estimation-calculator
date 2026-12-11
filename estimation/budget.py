# ANCHOR: budget
# PURPOSE: Рассчитывает себестоимость по позициям и цены предложения для двух марж.
# DEPENDENCIES: scope даёт полный объём, storage — ставки, расходы и параметры плана, catalog — правила.
# CRITICAL [CODE-02, CODE-08]: Суммировать с полной точностью и применять НДС каждой статьи отдельно.

from decimal import Decimal, localcontext
from typing import Literal

from .catalog import Catalog, RuleReference
from .effort import CALCULATION_CONTEXT, ZERO, EffortTotals
from .snapshot import ExpenseSnapshot, SettingsSnapshot, SnapshotRecord, TeamPlanSnapshot
from .types import Scope

ArticleId = Literal["labor", "warranty", "sla", "expenses"]


class LaborCost(SnapshotRecord):
    days: Decimal
    cost: Decimal | None


class SlotCost(SnapshotRecord):
    slot_id: str
    work_type_id: str
    profile_id: str
    grade: str
    hourly_rate: Decimal | None
    daily_rate: Decimal | None
    labor: LaborCost
    warranty: LaborCost
    sla: LaborCost


class ExpenseCost(ExpenseSnapshot):
    cost: Decimal


class Price(SnapshotRecord):
    net: Decimal
    vat: Decimal
    gross: Decimal


class BudgetArticle(SnapshotRecord):
    id: ArticleId
    days: Decimal | None = None
    cost: Decimal | None
    vat_rate: Decimal
    included: bool = True
    prices: tuple[Price | None, Price | None]


class Budget(SnapshotRecord):
    currency: Literal["RUB"]
    hours_per_day: int
    warranty_coefficient: Decimal
    sla_coefficient: Decimal
    warranty_years: int
    sla_years: int
    margins: tuple[Decimal, Decimal]
    articles: tuple[BudgetArticle, ...]
    slots: tuple[SlotCost, ...]
    expenses: tuple[ExpenseCost, ...]
    missing_rate_profiles: tuple[str, ...]
    labor_cost: Decimal | None
    total_cost: Decimal | None
    totals: tuple[Price | None, Price | None]
    rules: dict[str, RuleReference]


def labor_cost(days: Decimal, daily_rate: Decimal | None) -> LaborCost:
    cost = ZERO if not days else None if daily_rate is None else days * daily_rate
    return LaborCost(days=days, cost=cost)


def make_price(cost: Decimal | None, margin: Decimal, vat_rate: Decimal) -> Price | None:
    if cost is None:
        return None
    net = cost / (1 - margin)
    vat = net * vat_rate
    return Price(net=net, vat=vat, gross=net + vat)


def sum_costs(costs: list[Decimal | None]) -> Decimal | None:
    return None if any(cost is None for cost in costs) else sum((cost for cost in costs if cost is not None), ZERO)


def sum_prices(prices: list[Price | None]) -> Price | None:
    available = [price for price in prices if price is not None]
    if len(available) != len(prices):
        return None
    return Price(net=sum((price.net for price in available), ZERO),
                 vat=sum((price.vat for price in available), ZERO),
                 gross=sum((price.gross for price in available), ZERO))


def calculate_budget(totals: EffortTotals, settings: SettingsSnapshot, plan: TeamPlanSnapshot,
                     expenses: tuple[ExpenseSnapshot, ...], catalog: Catalog) -> Budget:
    whole_project = plan.scope == Scope.PROJECT
    labor_vat = settings.vat_project_labor if whole_project else settings.vat_version
    rates = {rate.profile_id: rate for rate in settings.rates}
    coefficients = {item.coefficient_id: item.value for item in settings.coefficients}
    warranty = coefficients["warranty"]
    sla = coefficients["sla"]
    hours = catalog.units.hours_per_day
    with localcontext(CALCULATION_CONTEXT):
        slots = []
        days_by_profile = {
            (slot.work_type_id, slot.slot_id, slot.profile_id): (
                totals.by_slot.get(slot.slot_id, ZERO) if not totals.by_slot_profile else ZERO
            )
            for slot in settings.slots
        }
        days_by_profile.update({key: days for key, days in totals.by_slot_profile.items() if days})
        for (work_id, slot_id, profile_id), days in days_by_profile.items():
            rate = rates.get(profile_id)
            hourly_rate = rate.amount if rate is not None else None
            daily_rate = hourly_rate * hours if hourly_rate is not None else None
            slots.append(SlotCost(
                slot_id=slot_id, work_type_id=work_id, profile_id=profile_id,
                grade=rate.grade if rate is not None else profile_id,
                hourly_rate=hourly_rate, daily_rate=daily_rate, labor=labor_cost(days, daily_rate),
                warranty=labor_cost(days * warranty * plan.warranty_years, daily_rate),
                sla=labor_cost(days * warranty * sla * plan.sla_years, daily_rate),
            ))

        articles = []
        for article_id in ("labor", "warranty", "sla"):
            lines = [getattr(slot, article_id) for slot in slots]
            cost = sum_costs([line.cost for line in lines])
            articles.append(BudgetArticle(
                id=article_id, days=sum((line.days for line in lines), ZERO), cost=cost,
                vat_rate=labor_vat, included=whole_project or article_id == "labor",
                prices=(make_price(cost, settings.margins[0], labor_vat),
                        make_price(cost, settings.margins[1], labor_vat)),
            ))
        expense_costs = tuple(ExpenseCost(**expense.model_dump(), cost=expense.quantity * expense.unit_cost)
                              for expense in expenses) if whole_project else ()
        if whole_project:
            cost = sum((expense.cost for expense in expense_costs), ZERO)
            vat_rate = settings.vat_expenses
            articles.append(BudgetArticle(
                id="expenses", cost=cost, vat_rate=vat_rate,
                prices=(make_price(cost, settings.margins[0], vat_rate),
                        make_price(cost, settings.margins[1], vat_rate)),
            ))
        included = [article for article in articles if article.included]
        return Budget(
            currency=catalog.units.currency, hours_per_day=hours,
            warranty_coefficient=warranty, sla_coefficient=sla,
            warranty_years=plan.warranty_years, sla_years=plan.sla_years,
            margins=settings.margins, articles=tuple(articles), slots=tuple(slots), expenses=expense_costs,
            missing_rate_profiles=tuple(sorted({slot.profile_id for slot in slots if slot.labor.cost is None})),
            labor_cost=sum_costs([article.cost for article in included if article.id != "expenses"]),
            total_cost=sum_costs([article.cost for article in included]),
            totals=(sum_prices([article.prices[0] for article in included]),
                    sum_prices([article.prices[1] for article in included])),
            rules={key: catalog.rule_reference(key) for key in (
                "labor_days", "warranty_days", "sla_days", "labor_cost", "version_cost",
                "expense_cost", "net_price", "gross_price", "contract_price",
            )},
        )
