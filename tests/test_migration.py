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
        self.migrate(command.downgrade, "base")
        self.assertEqual(self.tables(), {"alembic_version"})
        self.migrate(command.upgrade, "head")
        self.assertEqual(self.tables(), expected)

    def test_existing_rows_keep_decimal_values_and_nullable_references(self):
        self.migrate(command.upgrade, "head")
        project, task = uuid4(), uuid4()
        fraction = Decimal("0.12345678901234567890123456789")
        with psycopg.connect(self.schema_url) as connection:
            connection.execute("INSERT INTO projects (id, name, model_version) VALUES (%s, 'A', %s)", (project, MODEL_VERSION))
            connection.execute("INSERT INTO project_rates VALUES (%s, 'Middle', 'Middle', 1.25, 'RUB', 'hour')", (project,))
            connection.execute("""
                INSERT INTO project_slots VALUES
                    (%s, 'slot_1', 'backend', 'Middle', 0, TRUE),
                    (%s, 'slot_2', 'backend', 'Middle', 1, TRUE)
            """, (project, project))
            connection.execute("""
                INSERT INTO tasks (id, project_id, task_group, position, description)
                    VALUES (%s, %s, 'functional', 0, 'Shared task')
            """, (task, project))
            connection.execute("""
                INSERT INTO task_slots VALUES (%s, %s, 'slot_1', %s, 0), (%s, %s, 'slot_2', 0, NULL)
            """, (project, task, fraction, project, task))

        self.migrate(command.upgrade, "head")
        with psycopg.connect(self.schema_url) as connection:
            rows = connection.execute("""
                SELECT tasks.version_id, project_slots.profile_id, entered_days, manual_override
                FROM task_slots
                JOIN tasks ON tasks.id = task_slots.task_id
                JOIN project_slots ON project_slots.project_id = task_slots.project_id
                    AND project_slots.slot_id = task_slots.slot_id
                ORDER BY task_slots.slot_id
            """).fetchall()
        self.assertEqual(rows, [(None, "Middle", fraction, Decimal(0)), (None, "Middle", Decimal(0), None)])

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
