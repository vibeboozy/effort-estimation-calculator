# TESTS: catalog storage
# PURPOSE: Проверяет загрузку каталога, обработчики режимов и сериализацию типизированных снимков.
# DEPENDENCIES: calculation-models/, unittest, Pydantic.
# DO [TEST-01, TEST-10]: Проверять неизвестные режимы, неверные ссылки и границы числовых значений.

import json
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from pydantic import ValidationError

from estimation.catalog import CATALOG_FILES, CatalogError, load_catalog
from estimation.modes import MODEL_VERSION, MODE_REGISTRY, ModeInputs
from estimation.snapshot import ProjectSnapshot, SettingsSnapshot, TaskSlotSnapshot


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.source = CATALOG_FILES[MODEL_VERSION].read_text(encoding="utf-8")
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def load_modified(self, change):
        model = json.loads(self.source)
        change(model)
        return self.load_text(json.dumps(model, ensure_ascii=False))

    def load_text(self, source):
        destination = Path(self.temp_dir.name) / "catalog.json"
        destination.write_text(source, encoding="utf-8")
        return load_catalog(path=destination)

    def test_published_catalog_and_rule_reference(self):
        catalog = load_catalog()
        self.assertEqual(MODEL_VERSION, catalog.model_version)
        self.assertEqual((16, 84, 17), (len(catalog.work_types), len(catalog.rate_card), len(catalog.coefficients)))
        anchor = catalog.rule_reference("risk_management_slot_4")
        self.assertEqual((MODEL_VERSION, "/rules/risk_management_slot_4"), (anchor.model_version, anchor.json_pointer))
        self.assertEqual(Decimal("0.15"), load_catalog("2026-27.v3.web.1").coefficients["fixes"].value)

    def test_new_project_coefficients_match_excel_template(self):
        # Коэффициенты!B4:B20, по идентификаторам независимо от порядка каталога.
        expected = {
            "management": ".15", "fixes": ".2", "administration": "0", "manual_qa": ".4",
            "automated_qa": "0", "review": ".05", "unit_tests": ".2", "risk": ".2",
            "analysis": ".4", "design": "0", "specification": ".05", "docs": ".1",
            "approval": ".05", "meetings": "0", "training": "0", "warranty": ".1", "sla": ".1",
        }
        settings = SettingsSnapshot.from_catalog(load_catalog())
        self.assertEqual({key: Decimal(value) for key, value in expected.items()},
                         {item.coefficient_id: item.value for item in settings.coefficients})

    def test_template_team_and_review_defaults(self):
        catalog = load_catalog()
        # Длительность!D16:D31, Версия длительность!D20:D35 и D67:D82.
        short_team = {"backend": Decimal(1), "manual_qa": Decimal(1)}
        expected = {
            "project": short_team,
            "version_with_shared": short_team,
            "version_only": {
                "management": Decimal("2.5"), "specification": Decimal("3.5"), "analysis": Decimal(6),
                "architecture": Decimal(2), "backend": Decimal(30), "manual_qa": Decimal(9),
                "automated_qa": Decimal(3), "docs": Decimal(2), "devops": Decimal(".25"),
            },
        }
        for scope, team in expected.items():
            self.assertEqual({key: member.fte for key, member in catalog.scopes[scope].team.items() if member.fte}, team)
        # Оценка!BA3:BB3.
        self.assertEqual([slot.profile for slot in catalog.work_types["review"].slots[2:]], [
            "Java (Kotlin, Jmix, Scala) - Senior", "Java (Kotlin, Jmix, Scala) - Middle",
        ])

    def test_unknown_mode_is_rejected(self):
        with self.assertRaisesRegex(CatalogError, "/workTypes/fixes/mode.*unregistered"):
            self.load_modified(lambda model: model["workTypes"]["fixes"].update(mode="unknown"))

    def test_invalid_references_are_rejected(self):
        for field in ("profile", "coefficient"):
            with self.subTest(field=field), self.assertRaisesRegex(CatalogError, f"/workTypes/fixes.*{field}"):
                def change(model):
                    work = model["workTypes"]["fixes"]
                    target = work if field == "coefficient" else work["slots"][0]
                    target[field] = "unknown"

                self.load_modified(change)
        with self.assertRaisesRegex(CatalogError, "/scopes/project/team.*unknown"):
            self.load_modified(lambda model: model["scopes"]["project"]["team"].update(
                unknown={"fte": 0, "utilization": 0},
            ))

    def test_duplicate_ids_are_rejected(self):
        duplicate = self.source.replace('"hoursPerDay": 8,', '"hoursPerDay": 8, "hoursPerDay": 9,', 1)
        with self.assertRaisesRegex(CatalogError, "duplicate JSON key 'hoursPerDay'"):
            self.load_text(duplicate)
        with self.assertRaisesRegex(CatalogError, "duplicate slot ID"):
            self.load_modified(lambda model: model["workTypes"]["frontend"]["slots"][0].update(id="backend_slot_1"))

    def test_formula_text_does_not_change_dispatch(self):
        catalog = self.load_modified(lambda model: model["rules"].update(full_per_enabled="1 / 0"))
        work = catalog.work_types["fixes"]
        mode = MODE_REGISTRY[catalog.model_version][work.mode]
        inputs = ModeInputs(Decimal(0), Decimal(10), catalog.coefficients["fixes"].value, True, 4)
        self.assertEqual("1 / 0", catalog.rules[work.mode])
        self.assertEqual(Decimal("2"), mode(inputs))
        self.assertEqual(mode(inputs), mode(inputs))

    def test_modes_use_enabled_flags_and_minimum_divisor(self):
        modes = MODE_REGISTRY[MODEL_VERSION]
        inputs = ModeInputs(Decimal("2.5"), Decimal(10), Decimal("0.15"), False, 0)
        expected = {"manual": "2.5", "split_enabled": "0", "full_per_enabled": "0",
                    "all_slots_divide_by_enabled": "0"}
        self.assertEqual({key: Decimal(value) for key, value in expected.items()},
                         {key: mode(inputs) for key, mode in modes.items()})


class SnapshotTests(unittest.TestCase):
    def test_template_copy_and_decimal_serialization(self):
        catalog = load_catalog()
        settings = SettingsSnapshot.from_catalog(catalog)
        project = ProjectSnapshot(id=UUID(int=1), name="A", revision=0, model_version=MODEL_VERSION, settings=settings)
        catalog.rate_card.clear()
        body = json.loads(project.model_dump_json(by_alias=True))
        self.assertEqual(MODEL_VERSION, body["modelVersion"])
        self.assertEqual(["0.3", "0.5"], body["settings"]["margins"])
        self.assertEqual(84, len(body["settings"]["rates"]))
        self.assertEqual({("RUB", "hour")}, {(rate["currency"], rate["unit"]) for rate in body["settings"]["rates"]})
        self.assertEqual({"automated_qa_slot_2", "automated_qa_slot_3"}, {
            slot.slot_id for slot in settings.slots
            if slot.work_type_id == "automated_qa" and slot.profile_id == "Automated Testing - Middle"
        })

    def test_zero_override_and_input_bounds(self):
        slot = TaskSlotSnapshot(slot_id="backend_slot_1", entered_days=Decimal("0.125"), manual_override=Decimal(0))
        body = slot.model_dump(mode="json", by_alias=True)
        self.assertEqual({"slotId": "backend_slot_1", "enteredDays": "0.125", "manualOverride": "0",
                          "profileId": None, "workTypeId": None, "autoCalculate": False}, body)
        self.assertIsNone(TaskSlotSnapshot(slot_id=slot.slot_id, entered_days=0).manual_override)
        with self.assertRaises(ValidationError):
            TaskSlotSnapshot(slot_id=slot.slot_id, entered_days="-0.01")
        raw = SettingsSnapshot.from_catalog(load_catalog()).model_dump()
        raw["margins"] = ("0", "1")
        with self.assertRaises(ValidationError):
            SettingsSnapshot.model_validate(raw)
