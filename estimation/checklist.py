# ANCHOR: checklist
# PURPOSE: Читает пункты закреплённого каталога и сохраняет ответы проекта.
# DEPENDENCIES: catalog, projects, storage.
# CRITICAL [DB-06, SEC-04]: Записывать ответ под блокировкой ревизии проекта.
# DO [DB-05, CODE-09]: Хранить комментарии и статусы независимо от сметы.

from typing import Annotated, Self
from uuid import UUID

from psycopg import Connection
from pydantic import StringConstraints, model_validator

from . import projects
from .project_models import RevisionCommand
from .snapshot import ChecklistAnswerSnapshot, SnapshotRecord
from .types import Count, Identifier

LIMITED = "Учтено с ограничениями"


class EditChecklistAnswer(RevisionCommand):
    status: Identifier | None
    comment: Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]

    @model_validator(mode="after")
    def require_limitation_comment(self) -> Self:
        if self.status == LIMITED and not self.comment.strip():
            raise ValueError("provide a comment for a limitation")
        return self


class ChecklistItem(ChecklistAnswerSnapshot):
    label: str
    incomplete: bool


class Checklist(SnapshotRecord):
    revision: Count
    statuses: tuple[Identifier | None, ...]
    groups: dict[str, tuple[ChecklistItem, ...]]
    unreviewed: Count
    limited: Count


def read_checklist(db: Connection, project_id: UUID, model_version: str, revision: int) -> Checklist:
    catalog = projects.catalog_for_version(model_version)
    answers = {
        (row["group_id"], row["item_index"]): row for row in db.execute("""
            SELECT group_id, item_index, status, comment FROM checklist_answers WHERE project_id = %s
        """, (project_id,))
    }
    groups: dict[str, tuple[ChecklistItem, ...]] = {}
    unreviewed = limited = 0
    for group_id, labels in catalog.checklist.items():
        items = []
        for index, label in enumerate(labels):
            answer = answers.get((group_id, index))
            status, comment = (answer["status"], answer["comment"]) if answer else (None, "")
            unreviewed += status is None
            limited += status == LIMITED
            items.append(ChecklistItem(
                group_id=group_id, item_index=index, label=label, status=status, comment=comment,
                incomplete=status == LIMITED and not comment.strip(),
            ))
        groups[group_id] = tuple(items)
    return Checklist(revision=revision, statuses=catalog.checklist_statuses, groups=groups,
                     unreviewed=unreviewed, limited=limited)


def edit_answer(db: Connection, project_id: UUID, model_version: str, group_id: str,
                item_index: int, body: EditChecklistAnswer) -> None:
    catalog = projects.catalog_for_version(model_version)
    if not 0 <= item_index < len(catalog.checklist.get(group_id, ())):
        raise projects.NotFound("checklistItem")
    if body.status not in catalog.checklist_statuses:
        raise projects.UnknownSetting("checklistStatus")
    db.execute("""
        INSERT INTO checklist_answers (project_id, group_id, item_index, status, comment)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (project_id, group_id, item_index) DO UPDATE
        SET status = EXCLUDED.status, comment = EXCLUDED.comment
    """, (project_id, group_id, item_index, body.status, body.comment))
