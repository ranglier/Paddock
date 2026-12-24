"""Prêteurs d'une run (parents.borrowed) : principal, remplaçants, prêteur réellement utilisé ; compatibilité des runs
déjà enregistrées ; visibles du seul compte qui les a saisis. Identifiants factices."""

from __future__ import annotations

import json
from typing import Any

from paddock.app import load_domains
from paddock.core import db, guide, toolkit
from paddock.core.toolkit import NotFound, ToolError
from paddock.prep import model
from tests.test_prep_support import PrepTestCase

MAIN = "618204773951"
SECOND = "618204773952"
THIRD = "618204773953"


def lenders(**changes: Any) -> dict[str, Any]:
    return {"lender_id": MAIN, "lender_name": "Prêteur factice", "card_id": 900201, "score": 18294,
            "description": "Stamina 3 étoiles", "alternates": [
                {"lender_id": SECOND, "lender_name": "Second factice", "card_id": 900101, "score": 17000,
                 "affinity": 151, "note": "si le premier est plein"},
                {"lender_id": THIRD}], **changes}


class LendersTest(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ids = self.build_tree()

    def write(self, borrowed: dict[str, Any] | None) -> dict[str, Any]:
        run = self.get(f"run:{self.ids['run']}")["item"]
        self.tool("prep_update", {"node": "run", "id": run["id"], "base_revision": run["revision"],
                                  "changes": {"parents": {"owned": {"veteran_id": 5002}, "borrowed": borrowed}}})
        return self.read()

    def read(self) -> dict[str, Any]:
        return self.get(f"run:{self.ids['run']}")["item"]["parents"]["borrowed"]

    def stored(self) -> dict[str, Any]:
        with db.transaction(self.db_path, write=False) as conn:
            return json.loads(conn.execute("SELECT parents_json FROM prep_runs WHERE id = ?",
                                           (self.ids["run"],)).fetchone()[0])["borrowed"]

    def test_main_and_alternates_are_stored_and_read_with_names(self) -> None:
        got = self.write(lenders(chosen_lender_id=SECOND))
        self.assertEqual((got["lender_id"], got["lender_name"], got["card_id"], got["score"], got["description"]),
                         (MAIN, "Prêteur factice", 900201, 18294, "Stamina 3 étoiles"))
        self.assertEqual(got["uma"]["title"], "[Iron Test]")
        self.assertEqual(got["chosen_lender_id"], SECOND)
        second, third = got["alternates"]
        self.assertEqual((second["lender_id"], second["lender_name"], second["score"], second["affinity"],
                          second["note"], second["uma"]["title"]),
                         (SECOND, "Second factice", 17000, 151, "si le premier est plein", "[Dawn Test]"))
        self.assertEqual((third["lender_id"], third["uma"], third["lender"]), (THIRD, None, None))

    def test_run_saved_before_reads_unchanged(self) -> None:
        old = self.stored()
        self.assertEqual(old, {"lender_id": "402118557390", "description": "Stamina 3 étoiles"})
        got = self.read()
        self.assertEqual({k: got[k] for k in old}, old)
        self.assertNotIn("alternates", got)
        self.assertNotIn("chosen_lender_id", got)

    def test_read_back_can_be_written_and_reading_blocks_are_not_stored(self) -> None:
        first = self.write(lenders(chosen_lender_id=MAIN))
        self.assertEqual(self.write(first), first)
        stored = self.stored()
        for item in (stored, *stored["alternates"]):
            self.assertNotIn("lender", item)
            self.assertNotIn("uma", item)

    def test_prep_add_accepts_the_fields_and_numeric_ids(self) -> None:
        run = self.tool("prep_add", {"node": "run", "parent_id": self.ids["candidate"], "fields": {
            "kind": "build", "parents": {"borrowed": lenders(lender_id=int(MAIN), chosen_lender_id=int(MAIN))}}})
        lent = run["item"]["parents"]["borrowed"]
        self.assertEqual((lent["lender_id"], lent["chosen_lender_id"]), (MAIN, MAIN))

    def test_null_and_empty_values_mean_absent(self) -> None:
        got = self.write({"lender_id": MAIN, "lender_name": None, "score": None, "alternates": [],
                          "chosen_lender_id": None})
        self.assertEqual(self.stored(), {"lender_id": MAIN, "description": ""})
        self.assertNotIn("alternates", got)

    def test_malformed_values_are_refused(self) -> None:
        many = [{"lender_id": str(1000 + n)} for n in range(model.ALTERNATES_MAX + 1)]
        cases = [
            (lenders(score=0), "score"),
            (lenders(score="beaucoup"), "score"),
            (lenders(lender_name="x" * 201), "200"),
            (lenders(alternates={"lender_id": SECOND}), "alternates : liste"),
            (lenders(alternates=many), f"{model.ALTERNATES_MAX} remplaçants au plus"),
            (lenders(alternates=["x"]), "remplaçant 1"),
            (lenders(alternates=[{"lender_name": "Sans identifiant"}]), "remplaçant 1.*lender_id"),
            (lenders(alternates=[{"lender_id": "abc"}]), "chiffres"),
            (lenders(alternates=[{"lender_id": SECOND, "affinity": -1}]), "affinity"),
            (lenders(alternates=[{"lender_id": SECOND, "bogus": 1}]), "bogus"),
            (lenders(alternates=[{"lender_id": SECOND, "card_id": 111}]), "Carte d'uma 111 inconnue"),
            (lenders(alternates=[{"lender_id": MAIN}]), "deux fois"),
            (lenders(alternates=[{"lender_id": SECOND}, {"lender_id": SECOND}]), "deux fois"),
            (lenders(chosen_lender_id="999"), "chosen_lender_id"),
        ]
        for borrowed, message in cases:
            with self.assertRaisesRegex(ToolError, message, msg=str(borrowed)[:120]):
                self.write(borrowed)

    def test_main_card_is_checked_but_a_stored_one_can_be_written_back(self) -> None:
        with self.assertRaisesRegex(ToolError, "Carte d'uma 111 inconnue"):
            self.write(lenders(card_id=111))
        with db.transaction(self.db_path) as conn:          # run enregistrée avant ce contrôle
            conn.execute("UPDATE prep_runs SET parents_json = ? WHERE id = ?", (json.dumps(
                {"owned": None, "borrowed": {"lender_id": MAIN, "description": "", "card_id": 111}}), self.ids["run"]))
        old = self.read()
        self.assertIsNone(old["uma"])
        self.assertEqual(self.write(old)["card_id"], 111)

    def test_lender_ids_are_bounded_and_normalised(self) -> None:
        for bad in (str(2 ** 63), "9" * 20, "0", "000"):
            with self.assertRaisesRegex(ToolError, "lender_id", msg=bad):
                self.write({"lender_id": bad})
        got = self.write(lenders(lender_id="00" + MAIN, chosen_lender_id="0" + MAIN))
        self.assertEqual((got["lender_id"], got["chosen_lender_id"]), (MAIN, MAIN))
        with self.assertRaisesRegex(ToolError, "deux fois"):
            self.write(lenders(alternates=[{"lender_id": "0" + MAIN}]))
        self.assertEqual(self.write({"lender_id": str(2 ** 63 - 1)})["lender_id"], str(2 ** 63 - 1))

    def test_oversized_id_already_stored_is_still_readable(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE prep_runs SET parents_json = ? WHERE id = ?", (json.dumps(
                {"owned": {"veteran_id": 5002}, "borrowed": {"lender_id": "9" * 20, "description": ""}}),
                self.ids["run"]))
        run = self.get(f"run:{self.ids['run']}")["item"]
        self.assertFalse(run["parents"]["affinity"]["available"])
        self.assertNotIn("borrowed", run["parents"]["affinity"]["missing"][0])
        self.assertTrue(self.get(self.ids["prep"])["candidates"])

    def test_lenders_stay_in_their_account(self) -> None:
        self.write(lenders(chosen_lender_id=SECOND))
        with self.assertRaises(NotFound):
            self.get(f"run:{self.ids['run']}", account_id=self.other_id)
        self.assertNotIn(SECOND, json.dumps(self.list(account_id=self.other_id)))
        # Le contrôle de deck ne répète aucun identifiant de prêteur.
        block = json.dumps(self.get(f"run:{self.ids['run']}")["item"]["deck_check"])
        for ident in (MAIN, SECOND, THIRD):
            self.assertNotIn(ident, block)

    def test_tool_description_and_guide_give_the_format(self) -> None:
        load_domains()
        for text in (toolkit.TOOLS["prep_add"].description, toolkit.TOOLS["prep_update"].description,
                     guide.guide_text()):
            for word in ("lender_name", "score", "alternates", "chosen_lender_id"):
                self.assertIn(word, text)
