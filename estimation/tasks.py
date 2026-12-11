# MODULE: projects
# PURPOSE: Читает и сохраняет задачи и их позиции в границах проекта.
# DEPENDENCIES: projects.py, task_models.py, storage, psycopg.
# CRITICAL [SEC-02]: Проверять принадлежность задач, поставок и позиций текущему проекту.

from collections import defaultdict
from uuid import UUID, uuid4

from psycopg import Connection

from .projects import NotFound, UnknownSetting, require_version
from .snapshot import TaskSlotSnapshot, TaskSnapshot
from .task_models import CreateTask, EditTask, EditOverride, MoveTask, SlotInput

TASK_COLUMNS = "id, version_id, task_group AS \"group\", position, description, jira, explicit_positions"


def read_tasks(db: Connection, project_id: UUID, task_id: UUID | None = None) -> tuple[TaskSnapshot, ...]:
    condition = "project_id = %s" if task_id is None else "project_id = %s AND id = %s"
    params = (project_id,) if task_id is None else (project_id, task_id)
    rows = db.execute(f"SELECT {TASK_COLUMNS} FROM tasks WHERE {condition} ORDER BY position, id", params).fetchall()
    if task_id is not None and not rows:
        raise NotFound("task")
    slots: dict[UUID, list[TaskSlotSnapshot]] = defaultdict(list)
    condition = "project_id = %s" if task_id is None else "project_id = %s AND task_id = %s"
    for row in db.execute(f"""
        SELECT task_id, slot_id, entered_days, manual_override, profile_id, work_type_id, auto_calculate FROM task_slots
        WHERE {condition} ORDER BY slot_id
    """, params):
        slots[row.pop("task_id")].append(TaskSlotSnapshot(**row))
    return tuple(TaskSnapshot(**row, slots=slots[row["id"]]) for row in rows)


def next_position(db: Connection, project_id: UUID, group: str) -> int:
    return db.execute("""
        SELECT coalesce(max(position) + 1, 0) AS position FROM tasks
        WHERE project_id = %s AND task_group = %s
    """, (project_id, group)).fetchone()["position"]


def check_slots(db: Connection, project_id: UUID, slot_ids: list[str]) -> None:
    if slot_ids:
        matches = db.execute("""
            SELECT count(*) AS total FROM project_slots WHERE project_id = %s AND slot_id = ANY(%s)
        """, (project_id, slot_ids)).fetchone()["total"]
        if matches != len(slot_ids):
            raise UnknownSetting("slot")


def write_slots(db: Connection, project_id: UUID, task_id: UUID, slots: dict[str, SlotInput], explicit: bool) -> None:
    check_slots(db, project_id, [key for key, value in slots.items() if value.work_type_id is None])
    profiles = {value.profile_id for value in slots.values() if value.profile_id is not None}
    if profiles and db.execute("""
        SELECT count(*) AS total FROM project_rates WHERE project_id = %s AND profile_id = ANY(%s)
    """, (project_id, list(profiles))).fetchone()["total"] != len(profiles):
        raise UnknownSetting("profile")
    custom = {key: value for key, value in slots.items() if value.work_type_id is not None}
    if custom:
        work_types = {row["work_type_id"] for row in db.execute(
            "SELECT DISTINCT work_type_id FROM project_slots WHERE project_id = %s", (project_id,),
        )}
        for key, value in custom.items():
            if (value.work_type_id not in work_types or value.profile_id is None
                    or (not explicit and (value.manual_override is not None or value.auto_calculate))
                    or key != f"custom:{value.work_type_id}:{value.profile_id}"):
                raise UnknownSetting("custom_slot")
    with db.cursor() as cursor:
        cursor.executemany("""
            DELETE FROM task_slots WHERE project_id = %s AND task_id = %s AND slot_id = %s
        """, [(project_id, task_id, key) for key, value in custom.items() if not explicit and not value.entered_days])
        cursor.executemany("""
            INSERT INTO task_slots (project_id, task_id, slot_id, entered_days, manual_override,
                                    profile_id, work_type_id, auto_calculate)
            VALUES (%s, %s, %s, %s, %s, %s, %s, coalesce(%s, false))
            ON CONFLICT (task_id, slot_id) DO UPDATE
            SET entered_days = excluded.entered_days, manual_override = excluded.manual_override,
                profile_id = CASE WHEN %s THEN excluded.profile_id ELSE task_slots.profile_id END,
                auto_calculate = coalesce(%s, task_slots.auto_calculate)
        """, [(project_id, task_id, key, value.entered_days, value.manual_override,
               value.profile_id, value.work_type_id, value.auto_calculate,
               "profile_id" in value.model_fields_set, value.auto_calculate)
              for key, value in slots.items() if explicit or value.work_type_id is None or value.entered_days])
    if not explicit:
        return
    db.execute("""
        UPDATE task_slots s SET profile_id = p.profile_id
        FROM project_slots p WHERE s.project_id = %s AND s.task_id = %s AND s.profile_id IS NULL
          AND s.project_id = p.project_id AND s.slot_id = p.slot_id
    """, (project_id, task_id))
    if db.execute("""
        SELECT 1 FROM task_slots s
        LEFT JOIN project_slots p ON p.project_id = s.project_id AND p.slot_id = s.slot_id
        WHERE s.project_id = %s AND s.task_id = %s
        GROUP BY coalesce(s.work_type_id, p.work_type_id), s.profile_id
        HAVING count(*) > 1 LIMIT 1
    """, (project_id, task_id)).fetchone():
        raise UnknownSetting("duplicate_task_profile")


def create_task(db: Connection, project_id: UUID, command: CreateTask) -> UUID:
    require_version(db, project_id, command.version_id)
    task_id = uuid4()
    explicit = command.explicit_positions
    if explicit is None:
        explicit = not any(slot.work_type_id is None for slot in command.slots.values())
    db.execute("""
        INSERT INTO tasks (id, project_id, version_id, task_group, position, description, jira, explicit_positions)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (task_id, project_id, command.version_id, command.group,
          next_position(db, project_id, command.group), command.description, command.jira, explicit))
    write_slots(db, project_id, task_id, command.slots, explicit)
    return task_id


def edit_task(db: Connection, project_id: UUID, task_id: UUID, command: EditTask) -> None:
    task, = read_tasks(db, project_id, task_id)
    changes = command.model_fields_set
    require_version(db, project_id, command.version_id)
    group = command.group or task.group
    position = next_position(db, project_id, group) if group != task.group else task.position
    db.execute("""
        UPDATE tasks SET version_id = %s, task_group = %s, position = %s, description = %s, jira = %s
        WHERE project_id = %s AND id = %s
    """, (command.version_id if "version_id" in changes else task.version_id, group, position,
          command.description if "description" in changes else task.description,
          command.jira if "jira" in changes else task.jira, project_id, task_id))
    if command.delete_slots:
        db.execute("""
            DELETE FROM task_slots WHERE project_id = %s AND task_id = %s AND slot_id = ANY(%s)
        """, (project_id, task_id, list(command.delete_slots)))
    if command.slots:
        write_slots(db, project_id, task_id, command.slots, task.explicit_positions)


def copy_task(db: Connection, project_id: UUID, task_id: UUID) -> UUID:
    task, = read_tasks(db, project_id, task_id)
    new_id = uuid4()
    db.execute("""
        INSERT INTO tasks (id, project_id, version_id, task_group, position, description, jira, explicit_positions)
        SELECT %s, project_id, version_id, task_group, %s, description, jira, explicit_positions
        FROM tasks WHERE project_id = %s AND id = %s
    """, (new_id, next_position(db, project_id, task.group), project_id, task_id))
    db.execute("""
        INSERT INTO task_slots (project_id, task_id, slot_id, entered_days, manual_override,
                                profile_id, work_type_id, auto_calculate)
        SELECT project_id, %s, slot_id, entered_days, manual_override, profile_id, work_type_id, auto_calculate
        FROM task_slots WHERE project_id = %s AND task_id = %s
    """, (new_id, project_id, task_id))
    return new_id


def move_task(db: Connection, project_id: UUID, task_id: UUID, command: MoveTask) -> None:
    task, = read_tasks(db, project_id, task_id)
    ids = [row["id"] for row in db.execute("""
        SELECT id FROM tasks WHERE project_id = %s AND task_group = %s ORDER BY position, id
    """, (project_id, task.group))]
    index = ids.index(task_id)
    target = index + (-1 if command.direction == "up" else 1)
    if 0 <= target < len(ids):
        ids[index], ids[target] = ids[target], ids[index]
        with db.cursor() as cursor:
            cursor.executemany("UPDATE tasks SET position = %s WHERE project_id = %s AND id = %s",
                               [(position, project_id, item) for position, item in enumerate(ids)])


def delete_task(db: Connection, project_id: UUID, task_id: UUID) -> None:
    if db.execute("DELETE FROM tasks WHERE project_id = %s AND id = %s", (project_id, task_id)).rowcount != 1:
        raise NotFound("task")


def edit_override(db: Connection, project_id: UUID, task_id: UUID, slot_id: str, command: EditOverride) -> None:
    task, = read_tasks(db, project_id, task_id)
    if task.explicit_positions:
        result = db.execute("""
            UPDATE task_slots SET manual_override = %s WHERE project_id = %s AND task_id = %s AND slot_id = %s
        """, (command.manual_override, project_id, task_id, slot_id))
        if result.rowcount != 1:
            raise UnknownSetting("slot")
        return
    check_slots(db, project_id, [slot_id])
    db.execute("""
        INSERT INTO task_slots (project_id, task_id, slot_id, manual_override)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (task_id, slot_id) DO UPDATE SET manual_override = excluded.manual_override
    """, (project_id, task_id, slot_id, command.manual_override))
