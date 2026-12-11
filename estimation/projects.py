# ANCHOR: projects
# PURPOSE: Управляет проектами, поставками, командами и проектными настройками.
# DEPENDENCIES: catalog даёт начальные значения, storage — снимки и схему PostgreSQL.
# CRITICAL [DB-06, SEC-04]: Проверять ревизию и выполнять запись в одной транзакции
#   под блокировкой строки проекта.
# DO [DB-06]: При копировании назначать новые UUID и переназначать внутренние ссылки.

from datetime import date
from functools import lru_cache
from uuid import UUID, uuid4

from psycopg import Connection, sql

from .catalog import load_catalog
from .modes import MODEL_VERSION
from .project_models import (
    CreateExpense,
    EditExpense,
    EditForecast,
    EditNameAndArchive,
    EditSettings,
    EditTeam,
    ProjectDetail,
    ProjectSummary,
    WorkTypeOption,
)
from .snapshot import ExpenseSnapshot, ForecastSnapshot, SettingsSnapshot, TeamMemberSnapshot, TeamPlanSnapshot
from .types import Scope


class ProjectError(Exception):
    def __init__(self, resource: str):
        self.resource = resource


class NotFound(ProjectError):
    pass


class UnknownSetting(ProjectError):
    pass


class RevisionConflict(Exception):
    def __init__(self, expected: int, current: int):
        self.expected = expected
        self.current = current


catalog_for_version = lru_cache(maxsize=None)(load_catalog)

PROJECT_SUMMARY = """
    SELECT p.id, p.name, p.archived, p.revision, p.model_version, p.updated_at,
           s.margin_1, s.margin_2,
           EXISTS(SELECT 1 FROM tasks WHERE project_id = p.id) AS has_tasks,
           EXISTS(SELECT 1 FROM expenses WHERE project_id = p.id) AS has_expenses
    FROM projects p JOIN project_settings s ON s.project_id = p.id
"""


def summary(row: dict) -> ProjectSummary:
    price = None if row["has_tasks"] or row["has_expenses"] else 0
    return ProjectSummary(
        id=row["id"], name=row["name"], archived=row["archived"],
        revision=row["revision"], model_version=row["model_version"], updated_at=row["updated_at"],
        margins=(row["margin_1"], row["margin_2"]),
        effort_days=None if row["has_tasks"] else 0,
        price_with_vat=price, prices_with_vat=(price, price),
    )


def list_projects(db: Connection, name: str, archived: bool) -> list[ProjectSummary]:
    needle = name.strip().casefold()
    rows = db.execute(PROJECT_SUMMARY + """
        WHERE p.archived = %s
        ORDER BY p.updated_at DESC, p.id
    """, (archived,))
    return [summary(row) for row in rows if needle in row["name"].casefold()]


def get_settings(db: Connection, project_id: UUID) -> SettingsSnapshot:
    params = (project_id,)
    row = db.execute("""
        SELECT reserve_version_id, margin_1, margin_2, vat_project_labor,
               vat_expenses, vat_version, working_weekdays, disabled_auto_work_types
        FROM project_settings WHERE project_id = %s
    """, params).fetchone()
    if row is None:
        raise NotFound("project")
    return SettingsSnapshot(
        margins=(row.pop("margin_1"), row.pop("margin_2")),
        rates=db.execute("""
            SELECT profile_id, grade, amount, currency, unit FROM project_rates
            WHERE project_id = %s ORDER BY profile_id
        """, params).fetchall(),
        slots=db.execute("""
            SELECT slot_id, work_type_id, profile_id, position, enabled FROM project_slots
            WHERE project_id = %s ORDER BY work_type_id, position
        """, params).fetchall(),
        coefficients=db.execute("""
            SELECT coefficient_id, value FROM project_coefficients
            WHERE project_id = %s ORDER BY coefficient_id
        """, params).fetchall(),
        calendar_exceptions=db.execute("""
            SELECT day, is_working FROM calendar_exceptions WHERE project_id = %s ORDER BY day
        """, params).fetchall(),
        **row,
    )


def get_project(db: Connection, project_id: UUID) -> ProjectDetail:
    row = db.execute(PROJECT_SUMMARY + " WHERE p.id = %s", (project_id,)).fetchone()
    if row is None:
        raise NotFound("project")
    catalog = catalog_for_version(row["model_version"])
    return ProjectDetail(
        **summary(row).model_dump(),
        versions=db.execute("""
            SELECT id, name, archived FROM delivery_versions WHERE project_id = %s ORDER BY name, id
        """, (project_id,)).fetchall(),
        settings=get_settings(db, project_id),
        work_types={
            key: WorkTypeOption(label=work.label, basis=work.basis, coefficient=work.coefficient,
                                automatic=work.mode != "manual")
            for key, work in catalog.work_types.items()
        },
        coefficient_labels={key: entry.label for key, entry in catalog.coefficients.items()},
        version_labels=catalog.version_labels,
        selected_positions=db.execute("""
            SELECT coalesce(s.work_type_id, p.work_type_id) AS work_type_id,
                   coalesce(s.profile_id, p.profile_id) AS profile_id,
                   count(DISTINCT s.task_id) AS tasks,
                   count(DISTINCT s.task_id) FILTER (
                       WHERE s.auto_calculate AND t.explicit_positions AND t.task_group = 'functional'
                         AND coalesce(s.work_type_id, p.work_type_id) = ANY(%s)
                   ) AS automatic_tasks
            FROM task_slots s
            JOIN tasks t ON t.project_id = s.project_id AND t.id = s.task_id
            LEFT JOIN project_slots p ON p.project_id = s.project_id AND p.slot_id = s.slot_id
            WHERE s.project_id = %s
            GROUP BY 1, 2 ORDER BY 1, 2
        """, ([key for key, work in catalog.work_types.items() if work.mode != "manual"], project_id)).fetchall(),
    )


def create_project(db: Connection, name: str) -> UUID:
    catalog = catalog_for_version(MODEL_VERSION)
    project_id, version_id = uuid4(), uuid4()
    settings = SettingsSnapshot.from_catalog(catalog, reserve_version_id=version_id)
    start_date = date.today()
    db.execute("INSERT INTO projects (id, name, model_version) VALUES (%s, %s, %s)",
               (project_id, name, catalog.model_version))
    db.execute("INSERT INTO delivery_versions (id, project_id, name) VALUES (%s, %s, %s)",
               (version_id, project_id, "Версия №1"))
    db.execute("""
        INSERT INTO project_settings
            (project_id, reserve_version_id, margin_1, margin_2, vat_project_labor,
             vat_expenses, vat_version, working_weekdays, disabled_auto_work_types)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (project_id, settings.reserve_version_id, *settings.margins, settings.vat_project_labor, settings.vat_expenses,
          settings.vat_version, list(settings.working_weekdays), sorted(settings.disabled_auto_work_types)))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO project_rates (project_id, profile_id, grade, amount, currency, unit)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, [(project_id, rate.profile_id, rate.grade, rate.amount, rate.currency, rate.unit)
              for rate in settings.rates])
        cursor.executemany("""
            INSERT INTO project_slots (project_id, slot_id, work_type_id, profile_id, position, enabled)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, [(project_id, slot.slot_id, slot.work_type_id, slot.profile_id, slot.position, slot.enabled)
              for slot in settings.slots])
        cursor.executemany("""
            INSERT INTO project_coefficients (project_id, coefficient_id, value) VALUES (%s, %s, %s)
        """, [(project_id, coeff.coefficient_id, coeff.value) for coeff in settings.coefficients])
        cursor.executemany("""
            INSERT INTO forecast_settings (project_id, work_type_id, utilization, parallel_share)
            VALUES (%s, %s, %s, %s)
        """, [(project_id, key, member.utilization, member.parallel_share)
              for key, member in catalog.forecast_team.items()])
        cursor.executemany("""
            INSERT INTO checklist_answers (project_id, group_id, item_index) VALUES (%s, %s, %s)
        """, [(project_id, group_id, index) for group_id, items in catalog.checklist.items()
              for index, _ in enumerate(items)])
    insert_team_plan(db, project_id, Scope.PROJECT, None, start_date)
    insert_team_plan(db, project_id, Scope.VERSION_WITH_SHARED, version_id, start_date)
    insert_team_plan(db, project_id, Scope.VERSION_ONLY, version_id, start_date)
    return project_id


def insert_team_plan(db: Connection, project_id: UUID, scope: Scope, version_id: UUID | None,
                     start_date: date) -> UUID:
    row = db.execute("SELECT model_version FROM projects WHERE id = %s", (project_id,)).fetchone()
    defaults = catalog_for_version(row["model_version"]).scopes[scope]
    plan_id = uuid4()
    db.execute("""
        INSERT INTO team_plans (id, project_id, version_id, scope, start_date, include_extras_in_schedule,
                                releases, warranty_years, sla_years)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (plan_id, project_id, version_id, scope.value, start_date, defaults.include_extras_in_schedule,
          defaults.releases, defaults.warranty_years, defaults.sla_years))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO team_members (project_id, plan_id, work_type_id, fte, utilization)
            VALUES (%s, %s, %s, %s, %s)
        """, [(project_id, plan_id, key, member.fte, member.utilization)
              for key, member in defaults.team.items()])
    return plan_id


def get_team_plan(db: Connection, project_id: UUID, model_version: str,
                  scope: Scope, version_id: UUID | None) -> TeamPlanSnapshot:
    defaults = catalog_for_version(model_version).scopes[scope]
    saved = db.execute("""
        SELECT id, start_date, include_extras_in_schedule, releases, warranty_years, sla_years
        FROM team_plans WHERE project_id = %s AND scope = %s AND version_id IS NOT DISTINCT FROM %s
    """, (project_id, scope, version_id)).fetchone()
    members = {}
    if saved is not None:
        members = {row["work_type_id"]: TeamMemberSnapshot(**row) for row in db.execute("""
            SELECT work_type_id, fte, utilization FROM team_members WHERE project_id = %s AND plan_id = %s
        """, (project_id, saved["id"]))}
    else:
        baseline = db.execute("""
            SELECT coalesce(t.start_date, p.updated_at::date) AS start_date
            FROM projects p LEFT JOIN team_plans t ON t.project_id = p.id AND t.scope = 'project'
            WHERE p.id = %s
        """, (project_id,)).fetchone()
        saved = defaults.model_dump(exclude={"team"}) | baseline
    return TeamPlanSnapshot(
        **saved, scope=scope, version_id=version_id,
        team=tuple(members.get(key) or TeamMemberSnapshot(work_type_id=key, **member.model_dump())
                   for key, member in defaults.team.items()),
    )


def edit_team(db: Connection, project_id: UUID, model_version: str,
              scope: Scope, version_id: UUID | None, changes: EditTeam) -> None:
    plan = get_team_plan(db, project_id, model_version, scope, version_id)
    members = {member.work_type_id: member for member in plan.team}
    for key in changes.members or {}:
        if key not in members:
            raise UnknownSetting(key)

    plan_id = plan.id or insert_team_plan(db, project_id, scope, version_id, plan.start_date)
    db.execute("""
        UPDATE team_plans SET start_date = coalesce(%s, start_date),
            include_extras_in_schedule = coalesce(%s, include_extras_in_schedule),
            releases = coalesce(%s, releases), warranty_years = coalesce(%s, warranty_years),
            sla_years = coalesce(%s, sla_years)
        WHERE project_id = %s AND id = %s
    """, (changes.start_date, changes.include_extras_in_schedule, changes.releases, changes.warranty_years,
          changes.sla_years, project_id, plan_id))
    for key, change in (changes.members or {}).items():
        member = members[key].model_copy(update=change.model_dump(exclude_unset=True))
        db.execute("""
            INSERT INTO team_members (project_id, plan_id, work_type_id, fte, utilization)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (plan_id, work_type_id) DO UPDATE SET fte = excluded.fte, utilization = excluded.utilization
        """, (project_id, plan_id, key, member.fte, member.utilization))


def get_forecast_settings(db: Connection, project_id: UUID, model_version: str) -> tuple[ForecastSnapshot, ...]:
    saved = {row["work_type_id"]: ForecastSnapshot(**row) for row in db.execute("""
        SELECT work_type_id, utilization, parallel_share FROM forecast_settings WHERE project_id = %s
    """, (project_id,))}
    return tuple(saved.get(key) or ForecastSnapshot(work_type_id=key, **member.model_dump())
                 for key, member in catalog_for_version(model_version).forecast_team.items())


def edit_forecast(db: Connection, project_id: UUID, model_version: str, changes: EditForecast) -> None:
    settings = {member.work_type_id: member for member in get_forecast_settings(db, project_id, model_version)}
    for key in changes.directions:
        if key not in settings:
            raise UnknownSetting(key)
    for key, change in changes.directions.items():
        member = settings[key].model_copy(update=change.model_dump(exclude_unset=True))
        db.execute("""
            INSERT INTO forecast_settings (project_id, work_type_id, utilization, parallel_share)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (project_id, work_type_id) DO UPDATE
                SET utilization = excluded.utilization, parallel_share = excluded.parallel_share
        """, (project_id, key, member.utilization, member.parallel_share))


def lock_project(db: Connection, project_id: UUID, expected_revision: int) -> dict:
    row = db.execute("""
        SELECT name, revision, model_version FROM projects WHERE id = %s FOR UPDATE
    """, (project_id,)).fetchone()
    if row is None:
        raise NotFound("project")
    if row["revision"] != expected_revision:
        raise RevisionConflict(expected_revision, row["revision"])
    return row


def advance_revision(db: Connection, project_id: UUID) -> None:
    db.execute("""
        UPDATE projects SET revision = revision + 1, updated_at = clock_timestamp() WHERE id = %s
    """, (project_id,))


def edit_project(db: Connection, project_id: UUID, changes: EditNameAndArchive) -> None:
    db.execute("""
        UPDATE projects SET name = coalesce(%s, name), archived = coalesce(%s, archived)
        WHERE id = %s
    """, (changes.name, changes.archived, project_id))


def add_delivery(db: Connection, project_id: UUID, name: str) -> None:
    version_id = uuid4()
    db.execute("INSERT INTO delivery_versions (id, project_id, name) VALUES (%s, %s, %s)",
               (version_id, project_id, name))
    start_date = date.today()
    insert_team_plan(db, project_id, Scope.VERSION_WITH_SHARED, version_id, start_date)
    insert_team_plan(db, project_id, Scope.VERSION_ONLY, version_id, start_date)


def edit_delivery(db: Connection, project_id: UUID, version_id: UUID, changes: EditNameAndArchive) -> None:
    result = db.execute("""
        UPDATE delivery_versions SET name = coalesce(%s, name), archived = coalesce(%s, archived)
        WHERE project_id = %s AND id = %s
    """, (changes.name, changes.archived, project_id, version_id))
    if result.rowcount != 1:
        raise NotFound("version")


def require_version(db: Connection, project_id: UUID, version_id: UUID | None) -> None:
    if version_id is not None and db.execute("""
        SELECT 1 FROM delivery_versions WHERE project_id = %s AND id = %s
    """, (project_id, version_id)).fetchone() is None:
        raise NotFound("version")


def set_automatic_profiles(db: Connection, project_id: UUID, profiles_by_work: dict[str, set[str]]) -> None:
    profiles = set().union(*profiles_by_work.values())
    if profiles and db.execute("""
        SELECT count(*) AS total FROM project_rates WHERE project_id = %s AND profile_id = ANY(%s)
    """, (project_id, sorted(profiles))).fetchone()["total"] != len(profiles):
        raise UnknownSetting("profile")
    for work_id, profiles in profiles_by_work.items():
        existing = db.execute("""
            SELECT slot_id, profile_id, position FROM project_slots
            WHERE project_id = %s AND work_type_id = %s ORDER BY position
        """, (project_id, work_id)).fetchall()
        by_profile: dict[str, str] = {}
        for slot in existing:
            by_profile.setdefault(slot["profile_id"], slot["slot_id"])
        enabled = [by_profile[profile] for profile in profiles if profile in by_profile]
        db.execute("""
            UPDATE project_slots SET enabled = slot_id = ANY(%s)
            WHERE project_id = %s AND work_type_id = %s
        """, (enabled, project_id, work_id))
        next_position = existing[-1]["position"] + 1 if existing else 0
        with db.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO project_slots (project_id, slot_id, work_type_id, profile_id, position, enabled)
                VALUES (%s, %s, %s, %s, %s, TRUE)
            """, [(project_id, f"auto:{uuid4()}", work_id, profile, position)
                  for position, profile in enumerate(sorted(profiles - by_profile.keys()), next_position)])


def edit_settings(db: Connection, project_id: UUID, changes: EditSettings) -> None:
    require_version(db, project_id, changes.reserve_version_id)
    changed_work_types = (changes.disabled_auto_work_types or set()) | set(changes.automatic_profiles or {})
    if changed_work_types:
        row = db.execute("SELECT model_version FROM projects WHERE id = %s", (project_id,)).fetchone()
        catalog = catalog_for_version(row["model_version"])
        automatic = {key for key, work in catalog.work_types.items() if work.mode != "manual"}
        if not changed_work_types <= automatic:
            raise UnknownSetting("automatic_work_type")
    db.execute("""
        UPDATE project_settings
        SET reserve_version_id = CASE WHEN %s THEN %s ELSE reserve_version_id END,
            margin_1 = coalesce(%s, margin_1), margin_2 = coalesce(%s, margin_2),
            vat_project_labor = coalesce(%s, vat_project_labor),
            vat_expenses = coalesce(%s, vat_expenses), vat_version = coalesce(%s, vat_version),
            working_weekdays = coalesce(%s::smallint[], working_weekdays),
            disabled_auto_work_types = coalesce(%s::text[], disabled_auto_work_types)
        WHERE project_id = %s
    """, ("reserve_version_id" in changes.model_fields_set, changes.reserve_version_id,
          *(changes.margins or (None, None)), changes.vat_project_labor, changes.vat_expenses,
          changes.vat_version, sorted(changes.working_weekdays) if changes.working_weekdays is not None else None,
          sorted(changes.disabled_auto_work_types) if changes.disabled_auto_work_types is not None else None,
          project_id))

    for key, slot in (changes.slots or {}).items():
        result = db.execute("""
            UPDATE project_slots SET profile_id = %s, enabled = %s WHERE project_id = %s AND slot_id = %s
            AND EXISTS (SELECT 1 FROM project_rates WHERE project_id = %s AND profile_id = %s)
        """, (slot.profile_id, slot.enabled, project_id, key, project_id, slot.profile_id))
        if result.rowcount != 1:
            raise UnknownSetting("slot_or_profile")
    if changes.automatic_profiles:
        set_automatic_profiles(db, project_id, changes.automatic_profiles)
    for key, value in (changes.coefficients or {}).items():
        result = db.execute("""
            UPDATE project_coefficients SET value = %s WHERE project_id = %s AND coefficient_id = %s
        """, (value, project_id, key))
        if result.rowcount != 1:
            raise UnknownSetting("coefficient")
    if changes.calendar_exceptions is not None:
        db.execute("DELETE FROM calendar_exceptions WHERE project_id = %s", (project_id,))
        with db.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO calendar_exceptions (project_id, day, is_working) VALUES (%s, %s, %s)
            """, [(project_id, entry.day, entry.is_working) for entry in changes.calendar_exceptions])


def read_expenses(db: Connection, project_id: UUID) -> tuple[ExpenseSnapshot, ...]:
    return tuple(ExpenseSnapshot(**row) for row in db.execute("""
        SELECT id, subject, owner, quantity, unit_cost, comment
        FROM expenses WHERE project_id = %s ORDER BY id
    """, (project_id,)))


def create_expense(db: Connection, project_id: UUID, expense: CreateExpense) -> None:
    db.execute("""
        INSERT INTO expenses (id, project_id, subject, owner, quantity, unit_cost, comment)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (uuid4(), project_id, expense.subject, expense.owner, expense.quantity, expense.unit_cost, expense.comment))


def edit_expense(db: Connection, project_id: UUID, expense_id: UUID, changes: EditExpense) -> None:
    result = db.execute("""
        UPDATE expenses SET subject = coalesce(%s, subject), owner = coalesce(%s, owner),
            quantity = coalesce(%s, quantity), unit_cost = coalesce(%s, unit_cost),
            comment = coalesce(%s, comment)
        WHERE project_id = %s AND id = %s
    """, (changes.subject, changes.owner, changes.quantity, changes.unit_cost, changes.comment, project_id, expense_id))
    if not result.rowcount:
        raise NotFound("expense")


def delete_expense(db: Connection, project_id: UUID, expense_id: UUID) -> None:
    result = db.execute("DELETE FROM expenses WHERE project_id = %s AND id = %s", (project_id, expense_id))
    if not result.rowcount:
        raise NotFound("expense")


def duplicate_project(db: Connection, source: UUID, project: dict, name: str | None) -> UUID:
    target = uuid4()
    suffix = " (копия)"
    db.execute("INSERT INTO projects (id, name, model_version) VALUES (%s, %s, %s)",
               (target, name or project["name"][:200 - len(suffix)] + suffix, project["model_version"]))

    # Version UUIDs also occur in settings, tasks and both version-scoped plans.
    versions = {
        row["id"]: uuid4()
        for row in db.execute("SELECT id FROM delivery_versions WHERE project_id = %s", (source,))
    }
    for old_id, new_id in versions.items():
        db.execute("""
            INSERT INTO delivery_versions (id, project_id, name, archived)
            SELECT %s, %s, name, archived FROM delivery_versions WHERE project_id = %s AND id = %s
        """, (new_id, target, source, old_id))
    row = db.execute("SELECT reserve_version_id FROM project_settings WHERE project_id = %s",
                     (source,)).fetchone()
    db.execute("""
        INSERT INTO project_settings (project_id, reserve_version_id, margin_1, margin_2, vat_project_labor,
                                      vat_expenses, vat_version, working_weekdays, disabled_auto_work_types)
        SELECT %s, %s, margin_1, margin_2, vat_project_labor, vat_expenses, vat_version, working_weekdays,
               disabled_auto_work_types
        FROM project_settings WHERE project_id = %s
    """, (target, versions.get(row["reserve_version_id"]), source))

    for table, names in (
        ("project_rates", "profile_id grade amount currency unit"),
        ("project_slots", "slot_id work_type_id profile_id position enabled"),
        ("project_coefficients", "coefficient_id value"),
        ("calendar_exceptions", "day is_working"),
        ("forecast_settings", "work_type_id utilization parallel_share"),
        ("checklist_answers", "group_id item_index status comment"),
    ):
        columns = sql.SQL(", ").join(map(sql.Identifier, names.split()))
        db.execute(sql.SQL("""
            INSERT INTO {table} (project_id, {columns})
            SELECT %s, {columns} FROM {table} WHERE project_id = %s
        """).format(table=sql.Identifier(table), columns=columns), (target, source))

    for row in db.execute("SELECT id, version_id FROM tasks WHERE project_id = %s", (source,)):
        task = uuid4()
        db.execute("""
            INSERT INTO tasks (id, project_id, version_id, task_group, position, description, jira, explicit_positions)
            SELECT %s, %s, %s, task_group, position, description, jira, explicit_positions
            FROM tasks WHERE project_id = %s AND id = %s
        """, (task, target, versions.get(row["version_id"]), source, row["id"]))
        db.execute("""
            INSERT INTO task_slots (project_id, task_id, slot_id, entered_days, manual_override,
                                    profile_id, work_type_id, auto_calculate)
            SELECT %s, %s, slot_id, entered_days, manual_override, profile_id, work_type_id, auto_calculate
            FROM task_slots WHERE project_id = %s AND task_id = %s
        """, (target, task, source, row["id"]))
    for row in db.execute("SELECT id, version_id FROM team_plans WHERE project_id = %s", (source,)):
        plan = uuid4()
        db.execute("""
            INSERT INTO team_plans (id, project_id, version_id, scope, start_date,
                                    include_extras_in_schedule, releases, warranty_years, sla_years)
            SELECT %s, %s, %s, scope, start_date, include_extras_in_schedule, releases, warranty_years, sla_years
            FROM team_plans WHERE project_id = %s AND id = %s
        """, (plan, target, versions.get(row["version_id"]), source, row["id"]))
        db.execute("""
            INSERT INTO team_members (project_id, plan_id, work_type_id, fte, utilization)
            SELECT %s, %s, work_type_id, fte, utilization
            FROM team_members WHERE project_id = %s AND plan_id = %s
        """, (target, plan, source, row["id"]))
    db.execute("""
        INSERT INTO expenses (id, project_id, subject, owner, quantity, unit_cost, comment)
        SELECT gen_random_uuid(), %s, subject, owner, quantity, unit_cost, comment
        FROM expenses WHERE project_id = %s
    """, (target, source))
    return target
