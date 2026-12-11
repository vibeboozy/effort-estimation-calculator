# TESTS: api effort reserve scope plan forecast budget checklist
# PURPOSE: Проверяет расчёты и сохранение данных оценки через API на PostgreSQL.
# DEPENDENCIES: test_migration.py, FastAPI TestClient, calculation-models/.
# DO [TEST-01, TEST-02, TEST-03, TEST-04, TEST-05, TEST-06, TEST-07, TEST-08]:
#   Сверять расчёты с контрольными значениями ТЗ и повторять расчёт на той же дате.
# DO [TEST-09, TEST-10]: Проверять неизменность расчёта при записи ответа чек-листа и границы API.

from decimal import Decimal
from unittest.mock import patch
from urllib.parse import quote
from uuid import uuid4

import psycopg
from alembic import command
from fastapi.testclient import TestClient

from estimation.api import app
from estimation.catalog import load_catalog
from test_migration import PostgreSQLTestCase


class EstimateTests(PostgreSQLTestCase):
    def setUp(self):
        super().setUp()
        self.migrate(command.upgrade, "head")
        environment = patch.dict("os.environ", DATABASE_URL=self.schema_url)
        environment.start()
        self.addCleanup(environment.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.project = self.request("POST", "/api/v1/projects", 201, name="Оценка")
        self.path = f"/api/v1/projects/{self.project['id']}"
        self.version = self.project["versions"][0]["id"]
        self.revision = 0

    def request(self, method, path, expected_status, **body):
        response = self.client.request(method, path, json=body or None)
        self.assertEqual(response.status_code, expected_status, response.text)
        return response.json()

    def change(self, method, path, expected_status=200, **body):
        result = self.request(method, self.path + path, expected_status, expectedRevision=self.revision, **body)
        self.revision += 1
        self.assertEqual(result["revision"], self.revision)
        return result

    def estimate(self, **params):
        response = self.client.get(self.path + "/estimate", params={"date": "2026-12-10", **params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def add(self, description, days, **fields):
        self.change("POST", "/tasks", 201, description=description,
                    slots={slot: {"enteredDays": value} for slot, value in days.items()}, **fields)
        return next(row for row in self.estimate()["rows"] if row["description"] == description)

    def coefficients(self, **values):
        self.change("PATCH", "/settings", coefficients={key: values.get(key, "0")
                                                        for key in load_catalog().coefficients})

    def enable_template_automatic(self):
        catalog = load_catalog()
        self.change("PATCH", "/settings", disabledAutoWorkTypes=[], slots={
            slot.id: {"profileId": slot.profile, "enabled": slot.enabled}
            for work in catalog.work_types.values() if work.mode != "manual" for slot in work.slots
        })

    def set_fixture_rate(self, profile, amount):
        with psycopg.connect(self.schema_url) as db:
            db.execute("UPDATE project_rates SET amount = %s WHERE project_id = %s AND profile_id = %s",
                       (amount, self.project["id"], profile))

    def test_task_profiles_survive_copy_and_determine_budget_and_reserve(self):
        self.coefficients(risk=".2")
        java = "Java (Kotlin, Jmix, Scala) - Senior"
        dotnet, one_c = ".NET - Senior", "1C - Senior"
        rates = {rate["profileId"]: Decimal(rate["amount"]) for rate in self.project["settings"]["rates"]}
        custom = f"custom:backend:{one_c}"
        self.add("Java", {"backend_slot_2": "1"})
        self.change("POST", "/tasks", 201, description=".NET и 1С", slots={
            "backend_slot_2": {"profileId": dotnet, "enteredDays": "2"},
            custom: {"workTypeId": "backend", "profileId": one_c, "enteredDays": "3"},
        })
        result = self.estimate()
        self.assertEqual(Decimal(result["totals"]["days"]), Decimal("7.2"))
        self.assertEqual(Decimal(result["budget"]["articles"][0]["cost"]),
                         (rates[java] + 2 * rates[dotnet] + 3 * rates[one_c]) * Decimal("9.6"))
        task_id = next(row["taskId"] for row in result["rows"] if row["description"] == ".NET и 1С")
        path = f"/tasks/{task_id}"
        self.change("POST", path + "/duplicate", 201)
        self.assertEqual(Decimal(self.estimate()["totals"]["days"]), Decimal("13.2"))
        copy = self.request(
            "POST", self.path + "/duplicate", 201, expectedRevision=self.revision,
        )
        copied = self.request("GET", f"/api/v1/projects/{copy['id']}/estimate", 200)
        self.assertEqual(copied["budget"]["articles"], self.estimate()["budget"]["articles"])
        self.change("PATCH", path, slots={custom: {
            "workTypeId": "backend", "profileId": one_c, "enteredDays": "0",
        }})
        self.assertEqual(Decimal(self.estimate()["totals"]["days"]), Decimal("9.6"))
        self.request("PATCH", self.path + path, 422, expectedRevision=self.revision,
                     slots={"backend_slot_2": {"profileId": "Неизвестный", "enteredDays": "2"}})

    def test_preliminary_uses_direct_days_without_auto_work_or_reserve(self):
        row = self.add("Обследование", {"backend_slot_2": "5", "specification_slot_1": "2"}, group="preliminary")
        self.assertEqual(Decimal(row["totals"]["days"]), 7)
        result = self.estimate(includeExtrasInSchedule="false")
        self.assertEqual(Decimal(result["totals"]["days"]), 7)
        self.assertEqual(Decimal(result["scheduleTotals"]["days"]), 7)

    def test_selected_profiles_control_auto_effort_and_missing_resources(self):
        self.change("PATCH", "/settings", disabledAutoWorkTypes=[
            key for key in self.project["settings"]["disabledAutoWorkTypes"] if key not in {"analysis", "unit_tests"}
        ])
        backend = "custom:backend:.NET - Lead"
        analyst = "custom:analysis:System Analysis - Senior"
        analyst2 = "custom:analysis:System Analysis - Middle"
        coverage = "custom:unit_tests:Automated Testing - Senior"

        def position(key, days="0", auto=False):
            _, work, profile = key.split(":", 2)
            return {"workTypeId": work, "profileId": profile, "enteredDays": days, "autoCalculate": auto}

        self.change("POST", "/tasks", 201, description="Выбранные профили")
        empty = self.estimate()
        self.assertEqual(empty["schedule"]["missingResources"], [])
        task = f"/tasks/{next(row['taskId'] for row in empty['rows'] if row['taskId'])}"
        project = self.change("PATCH", task, slots={backend: position(backend, "10"), coverage: position(coverage)})
        self.assertEqual({row["profileId"] for row in project["selectedPositions"]},
                         {".NET - Lead", "Automated Testing - Senior"})
        result = self.estimate()
        self.assertEqual(result["schedule"]["missingResources"], [])
        self.assertEqual(Decimal(result["totals"]["days"]), 12)

        self.change("PATCH", task, slots={analyst: position(analyst, auto=True), analyst2: position(analyst2, auto=True)})
        result = self.estimate()
        self.assertEqual(result["schedule"]["missingResources"], ["analysis"])
        row = next(row for row in result["rows"] if row["taskId"])
        self.assertEqual([Decimal(slot["effectiveDays"]) for slot in row["slots"] if slot["workTypeId"] == "analysis"],
                         [Decimal(2), Decimal(2)])
        self.change("PATCH", task, deleteSlots=[analyst2], slots={coverage: position(coverage, auto=True)})
        result = self.estimate()
        self.assertEqual(set(result["schedule"]["missingResources"]), {"analysis", "unit_tests"})
        row = next(row for row in result["rows"] if row["taskId"])
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["analysis"]), 4)
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["unit_tests"]), 2)
        self.request("PATCH", self.path + task, 422, expectedRevision=self.revision, slots={
            "backend_slot_1": {"profileId": ".NET - Lead", "enteredDays": "2"},
        })
        project = self.change("PATCH", task, deleteSlots=[analyst, coverage])
        self.assertEqual([row["profileId"] for row in project["selectedPositions"]], [".NET - Lead"])
        self.assertEqual(self.estimate()["schedule"]["missingResources"], [])

    def test_project_automatic_work_uses_development_days_and_can_be_disabled(self):
        self.coefficients(analysis=".4", unit_tests=".2")
        self.assertIn("analysis", self.project["settings"]["disabledAutoWorkTypes"])
        self.assertFalse(any(slot["enabled"] for slot in self.project["settings"]["slots"]
                             if self.project["workTypes"][slot["workTypeId"]]["automatic"]))
        backend = "custom:backend:.NET - Lead"
        frontend_profile = next(slot["profileId"] for slot in self.project["settings"]["slots"]
                                if slot["workTypeId"] == "frontend")
        self.change("POST", "/tasks", 201, description="Авторасчёт по проекту", slots={
            backend: {"workTypeId": "backend", "profileId": ".NET - Lead", "enteredDays": "10"},
            f"custom:frontend:{frontend_profile}": {
                "workTypeId": "frontend", "profileId": frontend_profile, "enteredDays": "5",
            },
        })
        result = self.estimate()
        row = next(item for item in result["rows"] if item["taskId"])
        self.assertEqual(Decimal(row["totals"]["days"]), 15)
        enabled = [key for key in self.project["settings"]["disabledAutoWorkTypes"] if key not in {"analysis", "unit_tests"}]
        self.change("PATCH", "/settings", disabledAutoWorkTypes=enabled)
        self.assertEqual(Decimal(self.estimate()["totals"]["days"]), 15)
        self.change("PATCH", "/settings", automaticProfiles={
            "analysis": [".NET - Senior", ".NET - Senior"],
            "unit_tests": ["Automated Testing - Senior"],
        })
        result = self.estimate()
        row = next(item for item in result["rows"] if item["taskId"])
        analysts = [slot for slot in row["slots"] if slot["workTypeId"] == "analysis"]
        self.assertEqual(len(analysts), 1)
        self.assertTrue(analysts[0]["projectDefault"])
        self.assertEqual(analysts[0]["profileId"], ".NET - Senior")
        self.assertEqual(Decimal(analysts[0]["effectiveDays"]), 6)
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["unit_tests"]), 3)
        self.assertEqual(set(result["schedule"]["missingResources"]), {"analysis", "unit_tests", "frontend"})

        self.change("PATCH", "/settings", disabledAutoWorkTypes=[*enabled, "analysis"], automaticProfiles={"unit_tests": []})
        self.assertEqual(self.estimate()["schedule"]["missingResources"], ["frontend"])
        self.change("PATCH", "/settings", disabledAutoWorkTypes=enabled)
        self.assertEqual(set(self.estimate()["schedule"]["missingResources"]), {"analysis", "frontend"})
        self.change("PATCH", "/settings", disabledAutoWorkTypes=[*enabled, "analysis"])
        task = f"/tasks/{row['taskId']}"
        analyst = "custom:analysis:System Analysis - Senior"
        self.change("PATCH", task, slots={analyst: {
            "workTypeId": "analysis", "profileId": "System Analysis - Senior", "enteredDays": "3",
        }})
        row = self.request("GET", self.path + task, 200)
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["analysis"]), 3)
        self.assertEqual(set(self.estimate()["schedule"]["missingResources"]), {"analysis", "frontend"})
        copy = self.request("POST", self.path + "/duplicate", 201, expectedRevision=self.revision)
        self.assertEqual(set(copy["settings"]["disabledAutoWorkTypes"]), {*enabled, "analysis"})
        self.assertEqual([slot["profileId"] for slot in copy["settings"]["slots"]
                          if slot["workTypeId"] == "analysis" and slot["enabled"]], [".NET - Senior"])
        self.request("PATCH", self.path + "/settings", 422, expectedRevision=self.revision,
                     disabledAutoWorkTypes=["backend"])
        self.request("PATCH", self.path + "/settings", 422, expectedRevision=self.revision,
                     automaticProfiles={"analysis": ["Неизвестный профиль"]})

    def test_legacy_coverage_is_zero_if_every_position_is_disabled(self):
        self.change("PATCH", "/settings", disabledAutoWorkTypes=[], slots={
            slot["slotId"]: {"profileId": slot["profileId"], "enabled": False}
            for slot in self.project["settings"]["slots"]
        })
        row = self.add("Backend без авторасчёта", {"backend_slot_1": "10"})
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["unit_tests"]), 0)
        self.assertEqual(self.estimate()["schedule"]["missingResources"], [])

    def test_checklist_persists_without_changing_estimate(self):
        self.coefficients()
        self.add("Разработка", {"backend_slot_2": "8"}, versionId=self.version)
        before = self.estimate()
        self.assertGreater(Decimal(before["schedule"]["duration"]), 0)
        self.assertGreater(Decimal(before["budget"]["totals"][0]["gross"]), 0)
        catalog = load_catalog()
        group = next(iter(catalog.checklist))
        path = "/checklist/" + quote(group, safe="") + "/0"
        initial = self.request("GET", self.path + "/checklist", 200)
        self.assertEqual(list(initial["groups"]), list(catalog.checklist))
        self.assertEqual(initial["statuses"], list(catalog.checklist_statuses))
        self.assertEqual(initial["unreviewed"], sum(map(len, catalog.checklist.values())))
        item = initial["groups"][group][0]
        self.assertEqual(item["label"], catalog.checklist[group][0])
        self.assertIsNone(item["status"])
        self.assertEqual(item["comment"], "")

        status = "Учтено с ограничениями"
        comment = "Проверка только в тестовой среде <staging>"
        self.request("PATCH", self.path + path, 422, expectedRevision=self.revision, status=status, comment="  ")
        self.request("PATCH", self.path + path, 422, expectedRevision=self.revision, status="Другой", comment=comment)
        self.request("PATCH", self.path + "/checklist/" + quote(group, safe="") + "/999",
                     404, expectedRevision=self.revision, status=status, comment=comment)
        self.assertEqual(self.request("GET", self.path + "/checklist", 200), initial)
        self.change("PATCH", path, status=status, comment=comment)
        self.request("PATCH", self.path + path, 409, expectedRevision=self.revision - 1, status=None, comment="")
        reopened = self.request("GET", self.path + "/checklist", 200)
        self.assertEqual(reopened["groups"][group][0], {**item, "status": status, "comment": comment})
        self.assertEqual(reopened["limited"], 1)
        self.assertEqual(reopened["unreviewed"], initial["unreviewed"] - 1)
        self.assertEqual(self.estimate(), {**before, "revision": self.revision})

        copy = self.request("POST", self.path + "/duplicate", 201, expectedRevision=self.revision)
        copied_path = f"/api/v1/projects/{copy['id']}"
        self.assertEqual(self.request("GET", copied_path + "/checklist", 200), {**reopened, "revision": 0})
        self.request("PATCH", copied_path + path, 200, expectedRevision=0, status=None, comment="")
        self.assertEqual(self.request("GET", copied_path + "/checklist", 200), {**initial, "revision": 1})
        self.assertEqual(self.request("GET", self.path + "/checklist", 200), reopened)

    def test_spec_example_with_lead_manual_zero_and_auto(self):
        self.enable_template_automatic()
        self.change("PATCH", "/settings", coefficients={
            key: str(item.value) for key, item in load_catalog("2026-27.v3.web.1").coefficients.items()
        })
        row = self.add("ТЗ", {"backend_slot_2": "6", "frontend_slot_2": "4"})
        sums = row["totals"]["byWorkType"]
        for key, days in {"specification": "3", "approval": ".6", "manual_qa": "5", "fixes": "6",
                          "unit_tests": "0"}.items():
            self.assertEqual(Decimal(sums[key]), Decimal(days))
        task = f"/tasks/{row['taskId']}"
        self.change("PATCH", task, slots={"backend_slot_1": {"enteredDays": "2"},
                                          "backend_slot_2": {"enteredDays": "4"}})
        original = self.estimate()
        self.assertEqual(self.estimate(), original)
        row = self.request("GET", self.path + task, 200)
        for slot in row["slots"]:
            if slot["workTypeId"] == "unit_tests":
                self.assertEqual(Decimal(slot["effectiveDays"]), Decimal(".15"))
                self.assertEqual(slot["divisor"], 2)
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["unit_tests"]), Decimal(".6"))

        path = task + "/slots/specification_slot_1"
        result = self.change("PATCH", path, manualOverride="0")
        self.assertEqual(result, {"revision": self.revision, "slotId": "specification_slot_1",
                                  "manualOverride": "0", "calculatedDays": "0.75", "effectiveDays": "0"})
        conflict = self.request("PATCH", self.path + path, 409, expectedRevision=self.revision - 1,
                                manualOverride=None)
        self.assertEqual(conflict["currentRevision"], self.revision)
        changed = self.request("GET", self.path + task, 200)
        slots = {slot["slotId"]: slot for slot in changed["slots"]}
        self.assertEqual(slots["specification_slot_1"]["manualOverride"], "0")
        self.assertEqual(Decimal(slots["specification_slot_2"]["effectiveDays"]), Decimal(".75"))
        self.assertEqual(slots["approval_slot_1"]["rule"]["jsonPointer"], "/rules/split_enabled")
        self.assertEqual(Decimal(slots["approval_slot_1"]["basisDays"]), Decimal("2.25"))
        self.assertEqual(Decimal(changed["totals"]["byWorkType"]["approval"]), Decimal(".45"))
        self.assertEqual(Decimal(row["totals"]["byWorkType"]["management"])
                         - Decimal(changed["totals"]["byWorkType"]["management"]), Decimal(".18"))
        self.change("PATCH", path, manualOverride=None)
        self.assertEqual(self.request("GET", self.path + task, 200), row)
        self.assertEqual(self.estimate()["totals"], original["totals"])

    def test_reserve_and_independent_schedule_volume(self):
        self.enable_template_automatic()
        self.coefficients(risk=".4")
        self.add("Основная", {"backend_slot_2": "10"}, versionId=self.version)
        self.add("Дополнительная", {"backend_slot_2": "5"}, group="extra", versionId=self.version)
        estimate = self.estimate()
        self.assertEqual(Decimal(estimate["totals"]["days"]), 19)
        self.assertEqual(Decimal(estimate["scheduleTotals"]["days"]), 14)
        self.assertEqual(Decimal(self.estimate(includeExtrasInSchedule="true")["scheduleTotals"]["days"]), 19)
        budget = estimate["budget"]
        slot = next(slot for slot in budget["slots"] if slot["slotId"] == "backend_slot_2")
        self.assertEqual(Decimal(slot["labor"]["days"]), 19)
        self.assertEqual(Decimal(budget["articles"][0]["cost"]), 19 * Decimal(slot["dailyRate"]))
        self.assertEqual(self.estimate(includeExtrasInSchedule="true")["budget"], budget)

        self.coefficients(risk=".4", manual_qa=".5", management=".2")
        reserve = next(row for row in self.estimate()["rows"] if row["group"] == "reserve")
        slots = {slot["slotId"]: slot for slot in reserve["slots"]}
        qa, management = slots["manual_qa_slot_3"], slots["management_slot_4"]
        self.assertEqual(qa["rule"]["ruleId"], "risk_manual_qa_slot")
        self.assertEqual(Decimal(qa["basisDays"]), 4)
        self.assertEqual(Decimal(qa["effectiveDays"]), 1)
        self.assertEqual(management["rule"]["ruleId"], "risk_management_slot_4")
        self.assertEqual(Decimal(management["basisDays"]), 6)
        self.assertEqual(Decimal(management["effectiveDays"]), Decimal(".6"))
        self.assertEqual(Decimal(reserve["totals"]["days"]), Decimal("7.2"))

    def test_commercial_example_by_article_and_margin(self):
        self.coefficients()
        profile = next(slot["profileId"] for slot in self.project["settings"]["slots"]
                       if slot["slotId"] == "backend_slot_2")
        self.set_fixture_rate(profile, Decimal(875))
        self.add("Разработка", {"backend_slot_2": "10"}, versionId=self.version)
        self.change("POST", "/expenses", 201, subject="Лицензии", owner="Закупки", quantity="2.5",
                    unitCost="2800", comment="Годовая лицензия")
        self.change("PATCH", "/teams/project", warrantyYears=0, slaYears=0)

        budget = self.estimate()["budget"]
        self.assertEqual(list(map(Decimal, budget["margins"])), [Decimal(".3"), Decimal(".5")])
        labor, _, _, expenses = budget["articles"]
        self.assertEqual(Decimal(labor["cost"]), 70000)
        self.assertEqual(Decimal(expenses["cost"]), 7000)
        self.assertEqual([Decimal(article["prices"][0]["gross"]) for article in (labor, expenses)], [122000, 12000])
        self.assertEqual([Decimal(article["prices"][1]["gross"]) for article in (labor, expenses)], [170800, 16800])
        first, second = budget["totals"]
        self.assertEqual([Decimal(first[key]) for key in ("net", "vat", "gross")], [110000, 24000, 134000])
        self.assertEqual([Decimal(second[key]) for key in ("net", "vat", "gross")], [154000, 33600, 187600])
        self.assertEqual(budget["rules"]["gross_price"]["jsonPointer"], "/rules/gross_price")
        rows = self.request("GET", "/api/v1/projects", 200)
        self.assertEqual(list(map(Decimal, rows[0]["pricesWithVat"])), [134000, 187600])

        self.change("PATCH", "/settings", margins=["0", ".5"], vatVersion=".18", vatExpenses=".21")
        budget = self.estimate()["budget"]
        self.assertEqual(Decimal(budget["totals"][0]["gross"]), 93870)
        version = self.estimate(scope="version_only", versionId=self.version)["budget"]
        self.assertEqual(version["expenses"], [])
        self.assertEqual(Decimal(version["totals"][0]["gross"]), 82600)
        self.set_fixture_rate(profile, None)
        estimate = self.estimate()
        self.assertEqual(estimate["budget"]["missingRateProfiles"], [profile])
        self.assertEqual(estimate["budget"]["totals"], [None, None])
        self.assertEqual(Decimal(estimate["budget"]["articles"][-1]["cost"]), 7000)
        self.assertIn("budget_missing_rate", estimate["diagnostics"])
        self.assertEqual(Decimal(estimate["totals"]["days"]), 10)
        self.assertIsNotNone(estimate["schedule"]["duration"])

    def test_support_uses_independent_years_and_is_reference_for_deliveries(self):
        self.coefficients(warranty=".2", sla=".2")
        profile = next(slot["profileId"] for slot in self.project["settings"]["slots"]
                       if slot["slotId"] == "backend_slot_2")
        self.set_fixture_rate(profile, Decimal(125))
        self.change("PATCH", "/settings", slots={"backend_slot_3": {"enabled": True, "profileId": profile}})
        self.add("Разработка", {"backend_slot_2": "70", "backend_slot_3": "30"}, versionId=self.version)
        self.change("PATCH", "/teams/project", warrantyYears=2, slaYears=0)
        self.change("PATCH", f"/teams/version_only?versionId={self.version}", warrantyYears=1, slaYears=3)
        budget = self.estimate()["budget"]
        self.assertEqual([Decimal(article["days"]) for article in budget["articles"][:3]], [100, 40, 0])
        self.assertEqual([Decimal(article["cost"]) for article in budget["articles"][:3]], [100000, 40000, 0])
        self.assertEqual(Decimal(budget["laborCost"]), 140000)
        version = self.estimate(scope="version_only", versionId=self.version)["budget"]
        self.assertEqual([Decimal(article["days"]) for article in version["articles"]], [100, 20, 12])
        self.assertEqual([Decimal(article["cost"]) for article in version["articles"]], [100000, 20000, 12000])
        self.assertEqual([article["included"] for article in version["articles"]], [True, False, False])
        self.assertEqual(Decimal(version["totalCost"]), 100000)
        self.change("PATCH", "/teams/project", warrantyYears=0, slaYears=3)
        budget = self.estimate()["budget"]
        self.assertEqual([Decimal(article["cost"]) for article in budget["articles"][:3]], [100000, 0, 12000])

    def test_expense_validation_scope_and_full_precision(self):
        self.change("PATCH", "/settings", margins=["0", "0"], vatExpenses="0")
        for subject in ("Первый расход", "Второй расход"):
            self.change("POST", "/expenses", 201, subject=subject, quantity=".5", unitCost=".01")
        rows = self.request("GET", self.path + "/expenses", 200)
        path = self.path + "/expenses/" + rows[0]["id"]
        budget = self.estimate()["budget"]
        self.assertEqual([Decimal(row["cost"]) for row in budget["expenses"]], [Decimal(".005")] * 2)
        self.assertEqual(Decimal(budget["totals"][0]["gross"]), Decimal(".01"))
        for invalid in ("-.01", 0.1, None):
            self.request("PATCH", path, 422, expectedRevision=self.revision, subject="Отклонено", quantity=invalid)
        self.request("PATCH", path, 409, expectedRevision=self.revision - 1, quantity="0")
        other = self.request("POST", "/api/v1/projects", 201, name="Другой проект")
        foreign = f"/api/v1/projects/{other['id']}/expenses/{rows[0]['id']}"
        self.request("PATCH", foreign, 404, expectedRevision=0, quantity="0")
        self.request("DELETE", foreign, 404, expectedRevision=0)
        self.assertEqual(self.request("GET", self.path + "/expenses", 200), rows)

        self.change("PATCH", path.removeprefix(self.path), quantity="0", comment="Уточнено")
        edited = self.request("GET", self.path + "/expenses", 200)[0]
        self.assertEqual(Decimal(edited["quantity"]), 0)
        self.assertEqual(edited["comment"], "Уточнено")
        self.change("DELETE", path.removeprefix(self.path))
        self.assertEqual(Decimal(self.estimate()["budget"]["totals"][0]["gross"]), Decimal(".005"))

    def test_scope_and_reserve_delivery(self):
        self.coefficients()
        project = self.change("POST", "/versions", 201, name="Версия №2")
        second = next(item["id"] for item in project["versions"] if item["id"] != self.version)
        self.add("Общие", {"backend_slot_2": "2"})
        self.add("Первая", {"backend_slot_2": "3"}, versionId=self.version)
        self.add("Вторая", {"backend_slot_2": "5"}, versionId=second)
        for params, total in [({}, 10), ({"scope": "version_with_shared", "versionId": self.version}, 5),
                              ({"scope": "version_only", "versionId": self.version}, 3),
                              ({"scope": "version_with_shared"}, 2), ({"scope": "version_only"}, 2)]:
            estimate = self.estimate(**params)
            self.assertEqual(Decimal(estimate["totals"]["days"]), total)
            self.assertEqual(Decimal(estimate["projectTotals"]["days"]), 10)

        self.coefficients(risk=".4")
        before = self.estimate(scope="version_only", versionId=self.version)
        self.assertEqual(Decimal(before["totals"]["days"]), 7)
        self.change("PATCH", "/settings", reserveVersionId=second)
        first = self.estimate(scope="version_only", versionId=self.version)
        self.assertEqual(Decimal(first["totals"]["days"]), 3)
        self.assertEqual(first["projectTotals"], before["projectTotals"])
        self.assertEqual(Decimal(self.estimate(scope="version_only", versionId=second)["totals"]["days"]), 9)

    def test_task_lifecycle_and_validation_are_project_scoped(self):
        row = self.add("Первая", {"backend_slot_2": "1.234567890123456789"}, versionId=self.version)
        task = f"/tasks/{row['taskId']}"
        other = self.request("POST", "/api/v1/projects", 201, name="Другой")
        other_path = f"/api/v1/projects/{other['id']}"
        self.request("GET", other_path + task, 404)
        self.request("PATCH", other_path + task, 404, expectedRevision=0, description="Чужая")
        self.request("GET", self.path + "/estimate?versionId=" + other["versions"][0]["id"], 404)
        self.request("PATCH", self.path + task, 404, expectedRevision=self.revision,
                     versionId=other["versions"][0]["id"])
        for value in ("-1", 1.5):
            self.request("PATCH", self.path + task, 422, expectedRevision=self.revision,
                         slots={"backend_slot_2": {"enteredDays": value}})
        self.request("PATCH", self.path + task, 422, expectedRevision=self.revision, description="Откат",
                     slots={str(uuid4()): {"enteredDays": "0"}})
        self.assertEqual(self.request("GET", self.path + task, 200), row)
        self.assertEqual(self.estimate()["revision"], self.revision)

        self.change("POST", task + "/duplicate", 201)
        copied = [item for item in self.estimate()["rows"] if item["description"] == row["description"]]
        self.assertEqual(len(copied), 2)
        copy_id = copied[1]["taskId"]
        self.assertEqual(copied[1]["slots"], row["slots"])
        self.change("POST", f"/tasks/{copy_id}/move", direction="up")
        self.assertEqual(self.estimate()["rows"][0]["taskId"], copy_id)
        self.change("PATCH", task, versionId=None, group="extra", jira="ABC-1")
        changed = self.request("GET", self.path + task, 200)
        self.assertEqual((changed["versionId"], changed["group"], changed["jira"]), (None, "extra", "ABC-1"))
        self.assertEqual(changed["totals"]["days"], "1.234567890123456789")
        self.change("DELETE", task)
        self.request("GET", self.path + task, 404)

    def test_schedule_capacity_calendar_dates_and_blocked_resource(self):
        self.coefficients()
        start = "2026-12-11"
        empty = self.estimate(date=start)["schedule"]
        self.assertEqual(Decimal(empty["duration"]), 0)
        self.assertEqual(empty["fromCalculationDate"]["finishDate"], start)
        self.assertIsNone(empty["directions"][0]["share"])
        self.add("Backend", {"backend_slot_2": "8"})
        self.change("PATCH", "/teams/project", startDate=start, members={"backend": {"fte": "0.5", "utilization": "0.8"}})
        result = self.estimate()["schedule"]
        backend = next(row for row in result["directions"] if row["workTypeId"] == "backend")
        self.assertEqual((Decimal(backend["capacity"]), Decimal(result["duration"])), (8, 20))
        self.assertEqual(result["limitingWorkTypes"], ["backend"])
        self.assertEqual(result["rules"]["finish"]["jsonPointer"], "/rules/finish")
        self.assertEqual(result["fromPlanStart"], {
            "startDate": start, "finishDate": "2027-01-08", "workingDays": 20, "calendarDays": 28, "reason": None,
        })
        self.assertEqual(result["fromCalculationDate"]["finishDate"], "2027-01-07")

        holiday = {"day": "2026-12-14", "isWorking": False}
        saturday = {"day": "2026-12-12", "isWorking": True}
        self.change("PATCH", "/settings", calendarExceptions=[holiday])
        self.assertEqual(self.estimate()["schedule"]["fromPlanStart"]["finishDate"], "2027-01-11")
        self.change("PATCH", "/settings", calendarExceptions=[holiday, saturday])
        self.assertEqual(self.estimate()["schedule"]["fromPlanStart"]["finishDate"], "2027-01-08")
        self.change("PATCH", "/settings", workingWeekdays=[], calendarExceptions=[saturday])
        self.assertEqual(self.estimate()["schedule"]["fromPlanStart"]["reason"], "calendar_exhausted")

        self.change("PATCH", "/teams/project", members={"backend": {"fte": "0"}})
        blocked = self.estimate()
        self.assertIsNone(blocked["schedule"]["duration"])
        self.assertEqual(blocked["schedule"]["fromPlanStart"]["reason"], "missing_resource")
        self.assertEqual(blocked["schedule"]["missingResources"], ["backend"])
        self.assertEqual(Decimal(blocked["totals"]["days"]), 8)

    def test_schedule_rounds_each_direction_before_duration_and_preserves_ties(self):
        self.coefficients()
        self.add("Округление", {"backend_slot_2": "8.005", "frontend_slot_2": "8.01"})
        self.change("PATCH", "/teams/project", members={
            key: {"fte": "0.5", "utilization": "0.8"} for key in ("backend", "frontend")
        })
        result = self.estimate()
        schedule = result["schedule"]
        self.assertEqual(set(schedule["limitingWorkTypes"]), {"backend", "frontend"})
        self.assertEqual(Decimal(schedule["duration"]), Decimal("20.025"))
        self.assertEqual(schedule["fromPlanStart"]["workingDays"], 20)
        self.assertEqual(Decimal(result["scheduleTotals"]["days"]), Decimal("16.015"))

    def test_forecast_uses_project_fte_and_parallel_share_of_empty_directions(self):
        self.coefficients()
        self.add("Два направления", {"backend_slot_2": "10", "frontend_slot_2": "6"}, versionId=self.version)
        self.change("PATCH", "/teams/project", members={
            key: {"fte": "1", "utilization": "0"} for key in ("backend", "frontend")
        })
        self.change("PATCH", "/teams/version_only?versionId=" + self.version, members={"backend": {"fte": "0"}})
        keys = load_catalog().forecast_team
        self.change("PATCH", "/forecast", directions={key: {"utilization": "1", "parallelShare": "0.5"} for key in keys})
        result = self.estimate(scope="version_only", versionId=self.version)
        forecast = result["forecast"]
        self.assertIsNone(result["schedule"]["duration"])
        self.assertEqual(len(forecast["directions"]), 15)
        self.assertEqual(forecast["rules"]["mixed"]["jsonPointer"], "/rules/mixed")
        for key, days in (("sequential", 16), ("mixed", 13), ("parallel", 10)):
            self.assertEqual(Decimal(forecast["scenarios"][key]["days"]), days)
            self.assertEqual(round(Decimal(forecast["scenarios"][key]["months"]), 24), round(Decimal(days) / 21, 24))

        empty_key = next(key for key in keys if key not in {"backend", "frontend"})
        self.change("PATCH", "/forecast", directions={empty_key: {"parallelShare": "1"}})
        self.assertEqual(Decimal(self.estimate()["forecast"]["scenarios"]["mixed"]["days"]), Decimal("12.8"))
        self.change("PATCH", "/forecast", directions={"backend": {"utilization": "0"}})
        blocked = self.estimate()["forecast"]
        self.assertEqual(blocked["missingResources"], ["backend"])
        self.assertTrue(all(value is None for value in blocked["scenarios"].values()))

    def test_team_persistence_scope_copy_conflict_and_atomic_validation(self):
        self.coefficients(risk=".4")
        self.add("Общие", {"backend_slot_2": "10"})
        self.add("Допработы", {"backend_slot_2": "5"}, group="extra")
        self.add("Поставка", {"backend_slot_2": "3"}, versionId=self.version)
        self.change("PATCH", "/teams/version_only", includeExtrasInSchedule=True, members={"backend": {"fte": "0.25"}})
        self.change("PATCH", "/teams/version_with_shared", members={"backend": {"fte": "0.75"}})
        self.change("PATCH", "/teams/project", members={"backend": {"fte": "0.5"}})
        self.change("PATCH", "/forecast", directions={"backend": {"parallelShare": "0"}})
        before = self.estimate(scope="version_only")
        self.assertTrue(before["includeExtrasInSchedule"])
        self.assertEqual(Decimal(before["scheduleTotals"]["days"]), 15)
        self.assertEqual(Decimal(self.estimate(scope="version_only", includeExtrasInSchedule="false")["scheduleTotals"]["days"]), 10)
        self.assertEqual(len({before["schedule"]["plan"]["id"],
                              self.estimate(scope="version_with_shared")["schedule"]["plan"]["id"],
                              self.estimate()["schedule"]["plan"]["id"]}), 3)
        path = self.path + "/teams/version_only"
        for bad in ({"backend": {"fte": "-1"}}, {"backend": {"fte": 1.5}},
                    {"backend": {"utilization": "1.1"}}, {"backend": {"fte": "0"}, "unknown": {"fte": "1"}}):
            self.request("PATCH", path, 422, expectedRevision=self.revision, members=bad)
        self.request("PATCH", path, 409, expectedRevision=self.revision - 1, members={"backend": {"fte": "0"}})
        self.request("PATCH", self.path + "/forecast", 422, expectedRevision=self.revision,
                     directions={"backend": {"parallelShare": "1.01"}})
        other = self.request("POST", "/api/v1/projects", 201, name="Чужой")
        self.request("PATCH", path + "?versionId=" + other["versions"][0]["id"], 404,
                     expectedRevision=self.revision, members={"backend": {"fte": "0"}})
        self.assertEqual(self.estimate(scope="version_only"), before)

        copy = self.request("POST", self.path + "/duplicate", 201, expectedRevision=self.revision)
        copy_result = self.request("GET", f"/api/v1/projects/{copy['id']}/estimate?scope=version_only&date=2026-12-10", 200)
        self.assertNotEqual(copy_result["schedule"]["plan"]["id"], before["schedule"]["plan"]["id"])
        self.assertEqual(copy_result["schedule"]["directions"], before["schedule"]["directions"])
        self.assertEqual(copy_result["forecast"], before["forecast"])
