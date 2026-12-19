"""Outil calc du connecteur et point d'extension du chargeur d'affinité."""

from __future__ import annotations

import json

from paddock.calc import loaders, tools  # noqa: F401  (enregistre l'outil)
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from tests.support import DbTestCase
from tests.test_calc_affinity import REF, parent


class CalcToolTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(loaders.set_affinity_loader, loaders.affinity_loader())

    def call(self, args: dict) -> dict:
        tool = toolkit.TOOLS["calc"]
        self.assertFalse(tool.write)
        with db.transaction(self.db_path, write=False) as conn:
            result = tool.handler(ToolContext(conn, self.account_id), args)
        json.dumps(result)
        return result

    def test_speed_skill_gain(self) -> None:
        result = self.call({"name": "speed_skill_gain",
                            "args": {"speed_mps": 0.25, "base_duration_s": 3, "course_length_m": 2400}})
        self.assertAlmostEqual(result["value"], 1.8)
        self.assertEqual(result["name"], "speed_skill_gain")

    def test_aptitude_effect(self) -> None:
        self.assertEqual(self.call({"name": "aptitude_effect", "args": {"kind": "style", "rank": "S"}})["value"], 10)

    def test_unknown_or_bad_arguments(self) -> None:
        with self.assertRaises(ToolError):
            self.call({"name": "unknown_calculation", "args": {}})
        with self.assertRaises(ToolError):
            self.call({"name": "speed_skill_gain", "args": {"speed_mps": 1}})
        with self.assertRaises(ToolError):
            self.call({"name": "aptitude_effect", "args": {"kind": "style", "rank": "Z"}})

    def test_affinity_needs_a_loader(self) -> None:
        loaders.set_affinity_loader(None)
        with self.assertRaises(ToolError):
            self.call({"name": "affinity", "args": {"trainee_chara_id": 11, "parent1_id": 1, "parent2_id": 2}})

    def test_affinity_with_loader(self) -> None:
        seen = {}

        def loader(conn, account_id, args):
            seen["account_id"] = account_id
            return {"trainee": 11, "parent1": parent(12), "parent2": parent(13), **REF,
                    "freshness": {"reference": "2026-12-01"}}

        loaders.set_affinity_loader(loader)
        result = self.call({"name": "affinity", "args": {"trainee_chara_id": 11, "parent1_id": 1, "parent2_id": 2}})
        self.assertEqual(seen["account_id"], self.account_id)
        self.assertEqual(result["value"], 17 + 12 + 10)
        self.assertEqual(result["freshness"], {"reference": "2026-12-01"})

    def test_loader_errors_are_reported(self) -> None:
        def loader(conn, account_id, args):
            raise LookupError("Vétéran 2 introuvable")

        loaders.set_affinity_loader(loader)
        with self.assertRaises(ToolError) as ctx:
            self.call({"name": "affinity", "args": {"parent1_id": 1, "parent2_id": 2, "trainee_chara_id": 11}})
        self.assertIn("introuvable", str(ctx.exception))

    def test_list_of_calculations(self) -> None:
        result = self.call({"name": "list"})
        names = [c["name"] for c in result["calculations"]]
        self.assertEqual(names, ["affinity", "speed_skill_gain", "aptitude_effect", "skill_activation"])
        self.assertTrue(all(c["status"] for c in result["calculations"]))
