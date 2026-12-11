# TESTS: storage
# PURPOSE: Проверяет миграции, ограничения и сохранение существующих данных PostgreSQL.
# DEPENDENCIES: alembic.ini, migrations/versions, TEST_DATABASE_URL, psycopg.
# DO [DB-07, TEST-10]: Проверять существующие записи, точность, ограничения и откат транзакции.

import os
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from estimation.modes import MODEL_VERSION

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@unittest.skipUnless(TEST_DATABASE_URL, "set TEST_DATABASE_URL to run PostgreSQL integration tests")
class PostgreSQLTestCase(unittest.TestCase):
    def setUp(self):
        url = make_url(TEST_DATABASE_URL).set(drivername="postgresql")
        self.database_url = url.render_as_string(hide_password=False)
        schema = f"estimation_test_{uuid4().hex}"
        self.schema = sql.Identifier(schema)
        with psycopg.connect(self.database_url) as connection:
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addCleanup(self.drop_schema)
        url = url.update_query_dict({"options": f"-csearch_path={schema}"})
        self.schema_url = url.render_as_string(hide_password=False)

    def drop_schema(self):
        with psycopg.connect(self.database_url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(self.schema))

    def migrate(self, operation, revision):
        with patch.dict(os.environ, DATABASE_URL=self.schema_url):
            operation(Config(str(ALEMBIC_INI)), revision)


class MigrationTests(PostgreSQLTestCase):
    def tables(self):
        with psycopg.connect(self.schema_url) as connection:
            return {name for (name,) in connection.execute("""
                SELECT tablename FROM pg_tables WHERE schemaname = current_schema()
            """)}

    def test_empty_upgrade_downgrade_and_reapply(self):
        self.assertEqual(self.tables(), set())
        expected = {
            "alembic_version", "projects", "delivery_versions", "project_settings", "project_rates",
            "project_slots", "project_coefficients", "calendar_exceptions", "tasks", "task_slots",
            "team_plans", "team_members", "forecast_settings", "expenses", "checklist_answers",
        }
        self.migrate(command.upgrade, "head")
        self.assertEqual(self.tables(), expected)
        with psycopg.connect(self.schema_url) as connection:
            self.assertEqual(connection.execute("SELECT version_num FROM alembic_version").fetchall(),
                             [("0003_project_estimation",)])
        self.migrate(command.downgrade, "base")
        self.assertEqual(self.tables(), {"alembic_version"})
        self.migrate(command.upgrade, "head")
        self.assertEqual(self.tables(), expected)

    def test_existing_rows_keep_decimal_values_and_nullable_references(self):
        self.migrate(command.upgrade, "0002_schedule")
        project, task = uuid4(), uuid4()
        fraction = Decimal("0.12345678901234567890123456789")
        with psycopg.connect(self.schema_url) as connection:
            connection.execute("INSERT INTO projects (id, name, model_version) VALUES (%s, 'A', %s)", (project, MODEL_VERSION))
            connection.execute("INSERT INTO project_rates VALUES (%s, 'Middle', 'Middle', 1.25, 'RUB', 'hour')", (project,))
            connection.execute("INSERT INTO project_rates VALUES (%s, 'Lead', 'Lead', 2, 'RUB', 'hour')", (project,))
            connection.execute("""
                INSERT INTO project_slots VALUES
                    (%s, 'slot_1', 'backend', 'Middle', 0, TRUE),
                    (%s, 'slot_2', 'backend', 'Lead', 1, TRUE),
                    (%s, 'slot_3', 'backend', 'Lead', 2, TRUE)
            """, (project, project, project))
            connection.execute("""
                INSERT INTO tasks (id, project_id, task_group, position, description)
                    VALUES (%s, %s, 'functional', 0, 'Shared task')
            """, (task, project))
            connection.execute("""
                INSERT INTO task_slots VALUES
                    (%s, %s, 'slot_1', %s, 0), (%s, %s, 'slot_2', 1, NULL), (%s, %s, 'slot_3', 2, NULL)
            """, (project, task, fraction, project, task, project, task))
            old_project = uuid4()
            connection.execute("""
                INSERT INTO projects (id, name, model_version) VALUES (%s, 'Дубли Code Review', '2026-27.v3.web.2')
            """, (old_project,))
            connection.execute("""
                INSERT INTO project_settings
                    (project_id, margin_1, margin_2, vat_project_labor, vat_expenses, vat_version)
                VALUES (%s, .3, .5, .22, .2, .2)
            """, (old_project,))
            with connection.cursor() as cursor:
                cursor.executemany("INSERT INTO project_rates VALUES (%s, %s, %s, 1, 'RUB', 'hour')", [
                    (old_project, f"Java (Kotlin, Jmix, Scala) - {grade}", grade)
                    for grade in ("Lead", "Senior", "Middle")
                ])
            connection.execute("""
                INSERT INTO project_slots VALUES
                    (%s, 'review_slot_3', 'review', 'Java (Kotlin, Jmix, Scala) - Lead', 2, TRUE),
                    (%s, 'review_slot_4', 'review', 'Java (Kotlin, Jmix, Scala) - Lead', 3, TRUE)
            """, (old_project, old_project))
            review_task = uuid4()
            connection.execute("""
                INSERT INTO tasks (id, project_id, task_group, position, description)
                VALUES (%s, %s, 'functional', 0, 'Проверка кода')
            """, (review_task, old_project))
            connection.execute("""
                INSERT INTO task_slots (project_id, task_id, slot_id, entered_days)
                VALUES (%s, %s, 'review_slot_3', 1), (%s, %s, 'review_slot_4', 2)
            """, (old_project, review_task, old_project, review_task))

        self.migrate(command.upgrade, "head")
        with psycopg.connect(self.schema_url) as connection:
            reviewers = connection.execute("""
                SELECT profile_id FROM project_slots WHERE project_id = %s
                    AND slot_id IN ('review_slot_3', 'review_slot_4') ORDER BY slot_id
            """, (old_project,)).fetchall()
            self.assertEqual(reviewers, [
                ("Java (Kotlin, Jmix, Scala) - Senior",), ("Java (Kotlin, Jmix, Scala) - Middle",),
            ])
            self.assertEqual(connection.execute(
                "SELECT revision, model_version FROM projects WHERE id = %s", (old_project,),
            ).fetchone(), (1, "2026-27.v3.web.2"))
            self.assertEqual(connection.execute("""
                SELECT disabled_auto_work_types FROM project_settings WHERE project_id = %s
            """, (old_project,)).fetchone(), ([],))
            self.assertEqual(connection.execute("""
                SELECT profile_id, entered_days FROM task_slots WHERE task_id = %s ORDER BY slot_id
            """, (review_task,)).fetchall(), [(profile, days) for (profile,), days in zip(reviewers, (1, 2))])
            rows = connection.execute("""
                SELECT t.version_id, s.profile_id, s.entered_days, s.manual_override
                FROM task_slots s JOIN tasks t ON t.id = s.task_id
                WHERE t.id = %s AND t.explicit_positions AND NOT s.auto_calculate ORDER BY s.slot_id
            """, (task,)).fetchall()
        self.assertEqual(rows, [(None, "Middle", fraction, Decimal(0)), (None, "Lead", Decimal(3), None)])

    def test_constraints_and_rollback(self):
        self.migrate(command.upgrade, "head")
        a, b, version, rolled_back, plan = (uuid4() for _ in range(5))
        with psycopg.connect(self.schema_url) as connection:
            connection.execute("INSERT INTO projects (id, name, model_version) VALUES (%s, 'A', %s), (%s, 'B', %s)",
                               (a, MODEL_VERSION, b, MODEL_VERSION))
            connection.execute("INSERT INTO delivery_versions (id, project_id, name) VALUES (%s, %s, 'B1')", (version, b))
            connection.execute("""
                INSERT INTO team_plans (id, project_id, scope, start_date, include_extras_in_schedule,
                                        releases, warranty_years, sla_years)
                VALUES (%s, %s, 'project', CURRENT_DATE, FALSE, 1, 0, 0)
            """, (plan, a))
            connection.execute("INSERT INTO team_members VALUES (%s, %s, 'backend', 0.125, 0)", (a, plan))
            connection.execute("INSERT INTO project_settings VALUES (%s, NULL, 0, 0.5, 0.22, 0.2, 0.2, DEFAULT)", (a,))
            self.assertEqual(connection.execute("SELECT fte, utilization FROM team_members").fetchone(),
                             (Decimal("0.125"), Decimal(0)))
            connection.commit()

            with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                with connection.transaction():
                    connection.execute("INSERT INTO projects (id, name, model_version) VALUES (%s, 'C', %s)",
                                       (rolled_back, MODEL_VERSION))
                    connection.execute("""
                        INSERT INTO tasks VALUES (%s, %s, %s, 'functional', 0, 'Wrong delivery', NULL)
                    """, (uuid4(), rolled_back, version))
            self.assertIsNone(connection.execute("SELECT id FROM projects WHERE id = %s", (rolled_back,)).fetchone())

            rejected = (
                ("UPDATE project_settings SET margin_1 = 1 WHERE project_id = %s", a),
                ("UPDATE team_members SET fte = -0.01 WHERE project_id = %s", a),
                ("UPDATE team_members SET utilization = 1.01 WHERE project_id = %s", a),
                ("UPDATE team_members SET fte = 'NaN' WHERE project_id = %s", a),
                ("INSERT INTO expenses VALUES (gen_random_uuid(), %s, '', '', 1, -0.01, '')", a),
            )
            for statement, project in rejected:
                with self.subTest(statement=statement), self.assertRaises(psycopg.errors.CheckViolation):
                    with connection.transaction():
                        connection.execute(statement, (project,))
