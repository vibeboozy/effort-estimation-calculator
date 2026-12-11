# TESTS: projects api storage
# PURPOSE: Проверяет жизненный цикл проекта, копирование и конкурентные изменения через API.
# DEPENDENCIES: test_migration.py, FastAPI TestClient, psycopg.
# DO [TEST-09, TEST-10]: Проверять независимость копии, конфликт ревизий и откат ошибочных изменений.

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
from alembic import command
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from estimation.api import app
from estimation.catalog import load_catalog
from test_migration import PostgreSQLTestCase

PROJECTS = "/api/v1/projects"


class ProjectTests(PostgreSQLTestCase):
    def setUp(self):
        super().setUp()
        self.migrate(command.upgrade, "head")
        environment = patch.dict("os.environ", DATABASE_URL=self.schema_url)
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def create(self, name):
        response = self.client.post(PROJECTS, json={"name": name})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_create_reopen_search_archive_and_restore(self):
        project = self.create("Проект Альфа")
        other = self.create("Проект Бета")
        path = f"{PROJECTS}/{project['id']}"
        catalog = load_catalog()
        self.assertEqual(project["revision"], 0)
        self.assertEqual(project["modelVersion"], catalog.model_version)
        self.assertEqual(project["effortDays"], "0")
        self.assertEqual(project["priceWithVat"], "0")
        self.assertEqual(project["settings"]["workingWeekdays"], [1, 2, 3, 4, 5])
        self.assertEqual(len(project["settings"]["rates"]), len(catalog.rate_card))
        self.assertEqual([version["name"] for version in project["versions"]], ["Версия №1"])
        self.assertEqual(self.client.get(path).json(), project)
        self.assertEqual(self.client.get(f"{PROJECTS}/{other['id']}").json(), other)
        found = self.client.get(PROJECTS, params={"q": "АЛЬФА"}).json()
        self.assertEqual([row["id"] for row in found], [project["id"]])

        with psycopg.connect(self.schema_url) as db:
            args = (UUID(project["id"]),)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM team_plans WHERE project_id = %s", args).fetchone(), (3,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM team_members WHERE project_id = %s", args).fetchone(),
                             (3 * len(catalog.work_types),))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM forecast_settings WHERE project_id = %s", args).fetchone(),
                             (len(catalog.forecast_team),))
            checklist = db.execute("""
                SELECT COUNT(*), COUNT(status), COUNT(NULLIF(comment, ''))
                FROM checklist_answers WHERE project_id = %s
            """, args).fetchone()
            self.assertEqual(checklist, (sum(map(len, catalog.checklist.values())), 0, 0))

        for revision, archived in enumerate((True, False)):
            response = self.client.patch(path, json={"expectedRevision": revision, "archived": archived})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["revision"], revision + 1)
            rows = self.client.get(PROJECTS, params={"archived": archived, "q": "Альфа"}).json()
            self.assertEqual([row["id"] for row in rows], [project["id"]])
            self.assertTrue(all(row["id"] != project["id"] for row in
                                self.client.get(PROJECTS, params={"archived": not archived}).json()))

    def test_duplicate_remaps_relations_and_keeps_settings_independent(self):
        source = self.create("Исходный проект")
        source_id = source["id"]
        path = f"{PROJECTS}/{source_id}"
        version = source["versions"][0]["id"]
        task, expense = uuid4(), uuid4()
        response = self.client.post(path + "/versions", json={"expectedRevision": 0, "name": "Риски"})
        self.assertEqual(response.status_code, 201, response.text)
        risk_version = next(item["id"] for item in response.json()["versions"] if item["name"] == "Риски")
        response = self.client.patch(path + f"/versions/{version}", json={"expectedRevision": 1, "archived": True})
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.patch(path + "/settings", json={
            "expectedRevision": 2, "reserveVersionId": risk_version,
            "calendarExceptions": [{"day": "2027-01-09", "isWorking": True}],
        })
        self.assertEqual(response.status_code, 200, response.text)
        source = response.json()
        with psycopg.connect(self.schema_url) as db:
            db.execute("""
                INSERT INTO tasks (id, project_id, version_id, task_group, position, description)
                VALUES (%s, %s, %s, 'functional', 0, 'First'), (%s, %s, NULL, 'extra', 1, 'Shared')
            """, (task, UUID(source_id), UUID(version), uuid4(), UUID(source_id)))
            db.execute("INSERT INTO task_slots VALUES (%s, %s, 'backend_slot_1', 1.125, 0)",
                       (UUID(source_id), task))
            db.execute("INSERT INTO expenses VALUES (%s, %s, 'Expense', '', 0.125, 1, 'Comment')",
                       (expense, UUID(source_id)))
            db.execute("UPDATE checklist_answers SET status = 'Учтено с ограничениями', comment = 'Note' WHERE project_id = %s",
                       (UUID(source_id),))

        response = self.client.post(path + "/duplicate", json={"expectedRevision": 3})
        self.assertEqual(response.status_code, 201, response.text)
        copy = response.json()
        copy_id = copy["id"]
        self.assertNotEqual(copy_id, source_id)
        self.assertEqual(copy["modelVersion"], source["modelVersion"])
        self.assertEqual(copy["revision"], 0)
        self.assertEqual(self.client.get(path).json()["revision"], 3)
        versions = {item["name"]: item for item in copy["versions"]}
        self.assertNotEqual(versions["Версия №1"]["id"], version)
        self.assertTrue(versions["Версия №1"]["archived"])
        self.assertNotEqual(copy["settings"]["reserveVersionId"], risk_version)
        self.assertEqual(copy["settings"]["reserveVersionId"], versions["Риски"]["id"])
        for field in source["settings"].keys() - {"reserveVersionId"}:
            self.assertEqual(copy["settings"][field], source["settings"][field], field)

        with psycopg.connect(self.schema_url, row_factory=dict_row) as db:
            args = (UUID(copy_id),)
            tasks = db.execute("SELECT id, version_id FROM tasks WHERE project_id = %s ORDER BY position", args).fetchall()
            self.assertNotEqual(tasks[0]["id"], task)
            self.assertEqual(tasks[0]["version_id"], UUID(versions["Версия №1"]["id"]))
            self.assertIsNone(tasks[1]["version_id"])
            slot = db.execute("SELECT task_id, entered_days, manual_override FROM task_slots WHERE project_id = %s",
                              args).fetchone()
            self.assertEqual(slot, {"task_id": tasks[0]["id"], "entered_days": Decimal("1.125"), "manual_override": 0})
            copied_expense = db.execute("SELECT id, quantity, comment FROM expenses WHERE project_id = %s", args).fetchone()
            self.assertNotEqual(copied_expense["id"], expense)
            self.assertEqual((copied_expense["quantity"], copied_expense["comment"]), (Decimal("0.125"), "Comment"))
            plans = db.execute("""
                SELECT p.id, p.version_id, count(*) AS members FROM team_plans p
                JOIN team_members m ON m.plan_id = p.id WHERE p.project_id = %s GROUP BY p.id
            """, args).fetchall()
            self.assertEqual({row["version_id"] for row in plans} - {None}, {UUID(item["id"]) for item in versions.values()})
            self.assertEqual(len(plans), 5)
            self.assertTrue(all(row["members"] == len(copy["workTypes"]) for row in plans))
            original_plans = db.execute("SELECT id FROM team_plans WHERE project_id = %s", (UUID(source_id),))
            self.assertTrue({row["id"] for row in plans}.isdisjoint(row["id"] for row in original_plans))
            self.assertEqual(db.execute("SELECT DISTINCT comment FROM checklist_answers WHERE project_id = %s",
                                        args).fetchall(), [{"comment": "Note"}])

        rate = copy["settings"]["rates"][0]
        changed = self.client.patch(f"{PROJECTS}/{copy_id}/settings", json={
            "expectedRevision": 0, "rates": {rate["profileId"]: {"amount": "0", "grade": rate["grade"]}},
        })
        self.assertEqual(changed.status_code, 422, changed.text)
        self.assertEqual(self.client.get(f"{PROJECTS}/{copy_id}").json()["settings"]["rates"], copy["settings"]["rates"])
        self.assertEqual(self.client.get(path).json()["settings"]["rates"][0]["amount"], rate["amount"])

    def test_concurrent_commands_have_one_winner_and_one_conflict(self):
        project = self.create("Две вкладки")
        path = f"{PROJECTS}/{project['id']}"
        start = Barrier(2)

        def rename(name):
            with TestClient(app) as tab:
                revision = tab.get(path).json()["revision"]
                start.wait(timeout=10)
                return tab.patch(path, json={"expectedRevision": revision, "name": name})

        with ThreadPoolExecutor(max_workers=2) as threads:
            results = sorted(threads.map(rename, ("Первая правка", "Вторая правка")), key=lambda r: r.status_code)
        self.assertEqual([result.status_code for result in results], [200, 409])
        self.assertEqual(results[1].json(), {"code": "revision_conflict", "expectedRevision": 0, "currentRevision": 1})
        self.assertEqual(self.client.get(path).json()["name"], results[0].json()["name"])
        stale_copy = self.client.post(path + "/duplicate", json={"expectedRevision": 0})
        self.assertEqual(stale_copy.status_code, 409)
        self.assertEqual(len(self.client.get(PROJECTS).json()), 1)

    def test_validation_scopes_and_atomic_settings(self):
        first, second = self.create("Первый"), self.create("Второй")
        path = f"{PROJECTS}/{first['id']}"
        foreign_version = second["versions"][0]["id"]
        response = self.client.patch(path + f"/versions/{foreign_version}", json={"expectedRevision": 0, "name": "Чужая"})
        self.assertEqual(response.status_code, 404, response.text)
        response = self.client.patch(path + "/settings", json={"expectedRevision": 0, "reserveVersionId": foreign_version})
        self.assertEqual(response.status_code, 404, response.text)
        for changes in ({"margins": ["0", "1"]}, {"coefficients": {"risk": "-0.1"}},
                        {"coefficients": {"risk": 0.1}}, {"workingWeekdays": [1, 1]},
                        {"margins": ["0", "0.5"], "coefficients": {"risk": "0", "unknown": "0"}}):
            response = self.client.patch(path + "/settings", json={"expectedRevision": 0, **changes})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(self.client.get(path).json(), first)

        fraction = "0.12345678901234567890123456789"
        response = self.client.patch(path + "/settings", json={
            "expectedRevision": 0, "reserveVersionId": first["versions"][0]["id"],
            "margins": ["0", fraction], "coefficients": {"risk": "0"},
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["margins"], ["0", fraction])
        self.assertEqual(response.json()["revision"], 1)
        cleared = self.client.patch(path + "/settings", json={"expectedRevision": 1, "reserveVersionId": None})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertIsNone(cleared.json()["settings"]["reserveVersionId"])
