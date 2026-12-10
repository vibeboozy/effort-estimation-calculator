# ANCHOR: api
# PURPOSE: Публикует контракты FastAPI под /api/v1 и управляет транзакциями запросов.
# DEPENDENCIES: projects, estimation/tasks.py, effort, scope, plan, forecast, budget, checklist.
# CRITICAL [SEC-02, SEC-04]: Проверять принадлежность дочерних сущностей проекту
#   и возвращать HTTP 409 при устаревшей ревизии.

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import localcontext
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Connection, IsolationLevel, connect
from psycopg.errors import DataError
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from . import checklist, projects, tasks
from .budget import calculate_budget
from .effort import CALCULATION_CONTEXT, EffortRow, calculate_task
from .forecast import calculate_forecast
from .plan import calculate_schedule
from .project_models import (
    AddDelivery,
    CreateExpense,
    CreateProject,
    DuplicateProject,
    EditExpense,
    EditForecast,
    EditNameAndArchive,
    EditSettings,
    EditTeam,
    ProjectDetail,
    ProjectSummary,
    RevisionConflictResponse,
    RevisionCommand,
)
from .scope import Diagnostic, Estimate, calculate_estimate
from .snapshot import ExpenseSnapshot, ProjectSnapshot
from .task_models import CreateTask, EditOverride, EditTask, MoveTask, OverrideResult
from .types import Scope


@contextmanager
def database(*, read_only: bool = False) -> Iterator[Connection]:
    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql")
    with connect(url.render_as_string(hide_password=False), row_factory=dict_row) as db:
        if read_only:
            db.isolation_level = IsolationLevel.REPEATABLE_READ
            db.read_only = True
        yield db


def updated_project(db: Connection, project_id: UUID) -> ProjectDetail:
    projects.advance_revision(db, project_id)
    return projects.get_project(db, project_id)


def estimate_snapshot(db: Connection, project: ProjectSummary) -> ProjectSnapshot:
    return ProjectSnapshot(
        id=project.id, name=project.name, archived=project.archived, revision=project.revision,
        model_version=project.model_version,
        settings=projects.get_settings(db, project.id), tasks=tasks.read_tasks(db, project.id),
    )


def task_effort(db: Connection, project_id: UUID, task_id: UUID, model_version: str) -> EffortRow:
    task, = tasks.read_tasks(db, project_id, task_id)
    with localcontext(CALCULATION_CONTEXT):
        return calculate_task(task, projects.get_settings(db, project_id), projects.catalog_for_version(model_version))


app = FastAPI(title="Калькулятор оценки трудоёмкости")
router = APIRouter(prefix="/api/v1/projects", tags=["projects"])
conflict_response = {409: {"model": RevisionConflictResponse}}


@app.exception_handler(projects.RevisionConflict)
async def revision_conflict(request, error: projects.RevisionConflict) -> JSONResponse:
    response = RevisionConflictResponse(expected_revision=error.expected, current_revision=error.current)
    return JSONResponse(status_code=409, content=response.model_dump(by_alias=True))


@app.exception_handler(projects.NotFound)
async def not_found(request, error: projects.NotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"code": "not_found", "resource": error.resource})


@app.exception_handler(projects.UnknownSetting)
async def unknown_setting(request, error: projects.UnknownSetting) -> JSONResponse:
    return JSONResponse(status_code=422, content={"code": "unknown_setting", "resource": error.resource})


@app.exception_handler(DataError)
async def data_error(request, error: DataError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"code": "value_out_of_range"})


@router.get("")
def list_projects(q: str = Query(default="", max_length=200), archived: bool = False) -> list[ProjectSummary]:
    with database(read_only=True) as db:
        items = projects.list_projects(db, q, archived)
        calculation_date = date.today()
        for index, item in enumerate(items):
            if item.price_with_vat is None:
                catalog = projects.catalog_for_version(item.model_version)
                snapshot = estimate_snapshot(db, item)
                estimate = calculate_estimate(snapshot, catalog, Scope.PROJECT, None, calculation_date, True)
                plan = projects.get_team_plan(db, item.id, item.model_version, Scope.PROJECT, None)
                budget = calculate_budget(estimate.totals, snapshot.settings, plan,
                                          projects.read_expenses(db, item.id), catalog)
                prices = tuple(price.gross if price is not None else None for price in budget.totals)
                items[index] = item.model_copy(update={
                    "effort_days": estimate.totals.days, "price_with_vat": prices[0], "prices_with_vat": prices,
                })
        return items


@router.post("", status_code=201)
def create_project(body: CreateProject) -> ProjectDetail:
    with database() as db:
        return projects.get_project(db, projects.create_project(db, body.name))


@router.get("/{project_id}")
def get_project(project_id: UUID) -> ProjectDetail:
    with database(read_only=True) as db:
        return projects.get_project(db, project_id)


@router.patch("/{project_id}", responses=conflict_response)
def edit_project(project_id: UUID, body: EditNameAndArchive) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.edit_project(db, project_id, body)
        return updated_project(db, project_id)


@router.post("/{project_id}/duplicate", status_code=201, responses=conflict_response)
def duplicate_project(project_id: UUID, body: DuplicateProject) -> ProjectDetail:
    with database() as db:
        source = projects.lock_project(db, project_id, body.expected_revision)
        return projects.get_project(db, projects.duplicate_project(db, project_id, source, body.name))


@router.post("/{project_id}/versions", status_code=201, responses=conflict_response)
def add_version(project_id: UUID, body: AddDelivery) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.add_delivery(db, project_id, body.name)
        return updated_project(db, project_id)


@router.patch("/{project_id}/versions/{version_id}", responses=conflict_response)
def edit_version(project_id: UUID, version_id: UUID, body: EditNameAndArchive) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.edit_delivery(db, project_id, version_id, body)
        return updated_project(db, project_id)


@router.patch("/{project_id}/settings", responses=conflict_response)
def edit_settings(project_id: UUID, body: EditSettings) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.edit_settings(db, project_id, body)
        return updated_project(db, project_id)


@router.get("/{project_id}/estimate")
def get_estimate(
    project_id: UUID, scope: Scope = Scope.PROJECT,
    version_id: UUID | None = Query(default=None, alias="versionId"),
    calculation_date: date | None = Query(default=None, alias="date"),
    include_extras: bool | None = Query(default=None, alias="includeExtrasInSchedule"),
) -> Estimate:
    with database(read_only=True) as db:
        project = projects.get_project(db, project_id)
        projects.require_version(db, project_id, version_id)
        catalog = projects.catalog_for_version(project.model_version)
        selected_version = None if scope == Scope.PROJECT else version_id
        plan = projects.get_team_plan(db, project_id, project.model_version, scope, selected_version)
        project_plan = plan if scope == Scope.PROJECT else projects.get_team_plan(
            db, project_id, project.model_version, Scope.PROJECT, None,
        )
        forecast_settings = projects.get_forecast_settings(db, project_id, project.model_version)
        snapshot = ProjectSnapshot(
            id=project.id, name=project.name, archived=project.archived, revision=project.revision,
            model_version=project.model_version, versions=project.versions,
            settings=project.settings, tasks=tasks.read_tasks(db, project_id),
            expenses=projects.read_expenses(db, project_id) if scope == Scope.PROJECT else (),
        )
        effective_date = calculation_date or date.today()
        estimate = calculate_estimate(snapshot, catalog, scope, selected_version, effective_date,
                                      plan.include_extras_in_schedule if include_extras is None else include_extras)
        schedule = calculate_schedule(estimate.schedule_totals, plan, snapshot.settings, catalog, effective_date)
        forecast = calculate_forecast(estimate.project_totals, project_plan, forecast_settings, catalog)
        budget = calculate_budget(estimate.totals, snapshot.settings, plan, snapshot.expenses, catalog)
        diagnostics: list[Diagnostic] = []
        if budget.missing_rate_profiles:
            diagnostics.append("budget_missing_rate")
        if schedule.missing_resources:
            diagnostics.append("schedule_missing_resource")
        if any(result.reason == "calendar_exhausted"
               for result in (schedule.from_calculation_date, schedule.from_plan_start)):
            diagnostics.append("schedule_calendar_exhausted")
        if forecast.missing_resources:
            diagnostics.append("forecast_missing_resource")
        return estimate.model_copy(update={
            "schedule": schedule, "forecast": forecast, "budget": budget, "diagnostics": tuple(diagnostics),
        })


@router.get("/{project_id}/expenses")
def list_expenses(project_id: UUID) -> tuple[ExpenseSnapshot, ...]:
    with database(read_only=True) as db:
        projects.get_project(db, project_id)
        return projects.read_expenses(db, project_id)


@router.get("/{project_id}/checklist")
def get_checklist(project_id: UUID) -> checklist.Checklist:
    with database(read_only=True) as db:
        project = projects.get_project(db, project_id)
        return checklist.read_checklist(db, project_id, project.model_version, project.revision)


@router.patch("/{project_id}/checklist/{group_id}/{item_index}", responses=conflict_response)
def edit_checklist_answer(project_id: UUID, group_id: str, item_index: int,
                          body: checklist.EditChecklistAnswer) -> ProjectDetail:
    with database() as db:
        project = projects.lock_project(db, project_id, body.expected_revision)
        checklist.edit_answer(db, project_id, project["model_version"], group_id, item_index, body)
        return updated_project(db, project_id)


@router.post("/{project_id}/expenses", status_code=201, responses=conflict_response)
def create_expense(project_id: UUID, body: CreateExpense) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.create_expense(db, project_id, body)
        return updated_project(db, project_id)


@router.patch("/{project_id}/expenses/{expense_id}", responses=conflict_response)
def edit_expense(project_id: UUID, expense_id: UUID, body: EditExpense) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.edit_expense(db, project_id, expense_id, body)
        return updated_project(db, project_id)


@router.delete("/{project_id}/expenses/{expense_id}", responses=conflict_response)
def delete_expense(project_id: UUID, expense_id: UUID, body: RevisionCommand) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        projects.delete_expense(db, project_id, expense_id)
        return updated_project(db, project_id)


@router.patch("/{project_id}/teams/{scope}", responses=conflict_response)
def edit_team(project_id: UUID, scope: Scope, body: EditTeam,
              version_id: UUID | None = Query(default=None, alias="versionId")) -> ProjectDetail:
    with database() as db:
        project = projects.lock_project(db, project_id, body.expected_revision)
        projects.require_version(db, project_id, version_id)
        if scope == Scope.PROJECT and version_id is not None:
            raise projects.UnknownSetting("versionId")
        projects.edit_team(db, project_id, project["model_version"], scope, version_id, body)
        return updated_project(db, project_id)


@router.patch("/{project_id}/forecast", responses=conflict_response)
def edit_forecast(project_id: UUID, body: EditForecast) -> ProjectDetail:
    with database() as db:
        project = projects.lock_project(db, project_id, body.expected_revision)
        projects.edit_forecast(db, project_id, project["model_version"], body)
        return updated_project(db, project_id)


@router.get("/{project_id}/tasks/{task_id}")
def get_task(project_id: UUID, task_id: UUID) -> EffortRow:
    with database(read_only=True) as db:
        project = projects.get_project(db, project_id)
        return task_effort(db, project_id, task_id, project.model_version)


@router.post("/{project_id}/tasks", status_code=201, responses=conflict_response)
def create_task(project_id: UUID, body: CreateTask) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        tasks.create_task(db, project_id, body)
        return updated_project(db, project_id)


@router.patch("/{project_id}/tasks/{task_id}", responses=conflict_response)
def edit_task(project_id: UUID, task_id: UUID, body: EditTask) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        tasks.edit_task(db, project_id, task_id, body)
        return updated_project(db, project_id)


@router.delete("/{project_id}/tasks/{task_id}", responses=conflict_response)
def delete_task(project_id: UUID, task_id: UUID, body: RevisionCommand) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        tasks.delete_task(db, project_id, task_id)
        return updated_project(db, project_id)


@router.post("/{project_id}/tasks/{task_id}/duplicate", status_code=201, responses=conflict_response)
def copy_task(project_id: UUID, task_id: UUID, body: RevisionCommand) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        tasks.copy_task(db, project_id, task_id)
        return updated_project(db, project_id)


@router.post("/{project_id}/tasks/{task_id}/move", responses=conflict_response)
def move_task(project_id: UUID, task_id: UUID, body: MoveTask) -> ProjectDetail:
    with database() as db:
        projects.lock_project(db, project_id, body.expected_revision)
        tasks.move_task(db, project_id, task_id, body)
        return updated_project(db, project_id)


@router.patch("/{project_id}/tasks/{task_id}/slots/{slot_id}", responses=conflict_response)
def edit_override(project_id: UUID, task_id: UUID, slot_id: str, body: EditOverride) -> OverrideResult:
    with database() as db:
        project = projects.lock_project(db, project_id, body.expected_revision)
        tasks.edit_override(db, project_id, task_id, slot_id, body)
        row = task_effort(db, project_id, task_id, project["model_version"])
        slot = next(item for item in row.slots if item.slot_id == slot_id)
        projects.advance_revision(db, project_id)
        return OverrideResult(
            revision=project["revision"] + 1, slot_id=slot_id, manual_override=slot.manual_override,
            calculated_days=slot.calculated_days, effective_days=slot.effective_days,
        )


app.include_router(router)

frontend = Path(__file__).resolve().parents[1] / "ui" / "dist"
if (frontend / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/projects/{project_id}/estimate", include_in_schema=False)
    @app.get("/projects/{project_id}/settings", include_in_schema=False)
    @app.get("/projects/{project_id}/schedule", include_in_schema=False)
    @app.get("/projects/{project_id}/forecast", include_in_schema=False)
    @app.get("/projects/{project_id}/budget", include_in_schema=False)
    @app.get("/projects/{project_id}/checklist", include_in_schema=False)
    def project_page(project_id: UUID | None = None) -> FileResponse:
        return FileResponse(frontend / "index.html")
