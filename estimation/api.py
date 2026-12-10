# ANCHOR: api
# PURPOSE: Публикует контракты FastAPI под /api/v1 и управляет транзакциями запросов.
# DEPENDENCIES: projects — операции с проектами и проверка ревизии.
# CRITICAL [SEC-02, SEC-04]: Проверять принадлежность дочерних сущностей проекту
#   и возвращать HTTP 409 при устаревшей ревизии.

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Connection, IsolationLevel, connect
from psycopg.errors import DataError
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from . import projects
from .project_models import (
    AddDelivery,
    CreateProject,
    DuplicateProject,
    EditNameAndArchive,
    EditSettings,
    ProjectDetail,
    ProjectSummary,
    RevisionConflictResponse,
)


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
        return projects.list_projects(db, q, archived)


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


app.include_router(router)

frontend = Path(__file__).resolve().parents[1] / "ui" / "dist"
if (frontend / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/projects/{project_id}/estimate", include_in_schema=False)
    @app.get("/projects/{project_id}/settings", include_in_schema=False)
    def project_page(project_id: UUID | None = None) -> FileResponse:
        return FileResponse(frontend / "index.html")
