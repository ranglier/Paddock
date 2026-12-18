"""Préparation bornée : plafonds d'écriture (candidates, runs, rattachements), get paginé et lecture d'une run."""

from __future__ import annotations

import json
from unittest import mock

from paddock.core.toolkit import NotFound, ToolError
from paddock.prep import model
from tests.test_prep_support import PrepTestCase


class BoundsTest(PrepTestCase):
    def test_write_limits(self) -> None:
        ids = self.build_tree()
        with mock.patch.object(model, "CANDIDATES_MAX", 1):
            with self.assertRaisesRegex(ToolError, "1 candidates au plus"):
                self.tool("prep_add", {"node": "candidate", "parent_id": ids["prep"], "fields": {"card_id": 900201}})
        with mock.patch.object(model, "RUNS_MAX", 2):
            with self.assertRaisesRegex(ToolError, "2 runs au plus"):
                self.tool("prep_add", {"node": "run", "parent_id": ids["candidate"], "fields": {"kind": "build"}})
        with mock.patch.object(model, "ATTACHED_MAX", 2):
            with self.assertRaisesRegex(ToolError, "2 vétérans rattachés au plus"):
                self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 5002})
            # Modifier un rattachement existant reste possible au plafond.
            current = self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 5001,
                                                        "base_revision": 1, "label": "reserve"})
            self.assertEqual(current["item"]["label"], "reserve")

    def test_get_previews_attachments_and_says_how_to_read_more(self) -> None:
        ids = self.build_tree()
        with mock.patch.object(model, "ATTACHED_PREVIEW", 1):
            run = self.get(ids["prep"])["candidates"][0]["runs"][0]
        self.assertEqual(len(run["veterans"]), 1)
        self.assertEqual(run["veterans_total"], 2)
        self.assertIn(f"run:{ids['run']}", run["veterans_more"])
        full = self.get(f"run:{ids['run']}")
        self.assertEqual((full["node"], full["item"]["id"]), ("run", ids["run"]))
        self.assertEqual([v["veteran_id"] for v in full["item"]["veterans"]], [5003, 5001])
        self.assertIsNone(full["item"]["veterans_more"])
        cand = self.get(f"candidate:{ids['candidate']}")
        self.assertEqual(len(cand["item"]["runs"]), 2)
        with self.assertRaises(NotFound):
            self.get(f"run:{ids['run']}", account_id=self.other_id)
        with self.assertRaises(ToolError):
            self.get("run:abc")

    def test_get_size_budget_summarises_the_last_runs(self) -> None:
        ids = self.build_tree()
        first = self.get(ids["prep"])["candidates"][0]["runs"][0]
        with mock.patch.object(model, "GET_BUDGET", len(json.dumps(first, ensure_ascii=False)) + 1):
            got = self.get(ids["prep"])
        runs = got["candidates"][0]["runs"]
        self.assertTrue(runs[0]["detail"])
        self.assertFalse(runs[1]["detail"])
        self.assertEqual(runs[1]["id"], ids["parent_run"])
        self.assertNotIn("deck", runs[1])
        self.assertIn("run:", got["trimmed"])
        normal = self.get(ids["prep"])
        self.assertIsNone(normal["trimmed"])
        self.assertTrue(all(r["detail"] for r in normal["candidates"][0]["runs"]))

    def test_worst_case_fits_the_connector(self) -> None:
        ids = self.build_tree()
        got = self.get(ids["prep"])
        self.assertLess(len(json.dumps(got, ensure_ascii=False)), model.GET_BUDGET + 20_000)
        self.assertLess(model.GET_BUDGET + 20_000, 80_000)

    def test_compare_items_carry_revision(self) -> None:
        ids = self.build_tree()
        out = self.tool("run_compare", {"run_id": ids["run"]})
        self.assertEqual([i["revision"] for i in out["veterans"]["items"]], [1, 1])

    def test_target_cm_carries_the_course(self) -> None:
        ids = self.build_tree()
        cm = self.get(ids["prep"])["target"]["cm"]
        self.assertEqual((cm["track_name"], cm["distance"], cm["surface"]), ("Test Racecourse", 1600, "dirt"))
