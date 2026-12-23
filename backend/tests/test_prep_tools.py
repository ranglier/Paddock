"""Préparations : arbre créé par les outils, lecture, révisions, isolement des comptes, cascade, validation."""

from __future__ import annotations

from paddock.core import toolkit
from paddock.core.toolkit import ToolError
from tests.test_prep_support import PrepTestCase


class TreeTest(PrepTestCase):
    def test_registry(self) -> None:
        self.assertEqual(toolkit.KINDS["preparation"].scope, "account")
        for name in ("prep_create", "prep_update", "prep_add", "prep_remove", "prep_attach_veteran",
                     "prep_detach_veteran"):
            self.assertTrue(toolkit.TOOLS[name].write, name)
        self.assertFalse(toolkit.TOOLS["run_compare"].write)

    def test_full_tree_is_read_back_with_names(self) -> None:
        ids = self.build_tree()
        got = self.get(ids["prep"])
        self.assertEqual((got["title"], got["state"], got["state_label"], got["revision"]),
                         ("CM de test", "draft", "brouillon", 1))
        self.assertEqual(got["target"]["cm"]["name"], "Test Cup")
        self.assertEqual(got["target"]["cm"]["date_status"], "confirmed")
        description = got["target"]["description"]
        self.assertEqual((description["surface"], description["distance"], description["date_status"]),
                         ("turf", 2000, "estimated"))
        self.assertIsNone(description["weather"])
        self.assertEqual(got["counts"], {"candidates": 1, "runs": 2, "veterans": 2})
        self.assertIn("reference", got["freshness"])
        cand = got["candidates"][0]
        self.assertEqual((cand["card_id"], cand["uma"]["title"], cand["owned"], cand["style"]),
                         (900101, "[Dawn Test]", True, "pace"))
        build, parent = cand["runs"]
        self.assertEqual((build["kind"], build["card_id"], build["scenario"]["name"]), ("build", 900101,
                                                                                      "Test Scenario"))
        self.assertEqual([d["support_card_id"] for d in build["deck"]], [30901, 30902])
        self.assertEqual(build["deck"][0]["owned"], {"level": 50, "limit_break_count": 4})
        self.assertEqual(build["deck"][0]["title"], "[Test Card]")
        self.assertEqual(build["stat_targets"], {"speed": 1200, "stamina": 800})
        self.assertEqual([p["category"] for p in build["purchases"]], ["accel", "debuff"])
        self.assertEqual(build["purchases"][0]["skills"][0],
                         {"skill_id": 290001, "name": "Front Push", "note": "si l'indice tombe"})
        self.assertEqual(build["keep_rule"][2]["skills"], [{"skill_id": 290001, "name": "Front Push"}])
        self.assertEqual(build["keep_rule"][4]["factor_name"], "Speed")
        self.assertEqual(build["parents"]["owned"]["veteran"]["id"], 5002)
        self.assertEqual(build["parents"]["borrowed"]["lender_id"], "402118557390")
        self.assertEqual([v["veteran_id"] for v in build["veterans"]], [5003, 5001])
        reserve = build["veterans"][0]
        self.assertEqual((reserve["label"], reserve["label_text"]), ("reserve", "réserve"))
        summary = reserve["veteran"]
        self.assertEqual((summary["title"], summary["aptitudes"]["medium"], summary["status"]),
                         ("[Dawn Test]", "S", "in_game"))
        self.assertEqual((parent["kind"], parent["card_id"], parent["uma"]["title"]), ("parent", 900201,
                                                                                      "[Iron Test]"))

    def test_list_summary_and_filter(self) -> None:
        ids = self.build_tree()
        self.tool("prep_create", {"title": "Autre", "state": "done"})
        listed = self.list()
        self.assertEqual(listed["total"], 2)
        item = next(i for i in listed["items"] if i["id"] == ids["prep"])
        self.assertEqual((item["candidates"], item["runs"]), (1, 2))
        self.assertEqual((item["target"]["cm_name"], item["target"]["distance"], item["target"]["surface"]),
                         ("Test Cup", 2000, "turf"))
        self.assertEqual(item["target"]["date_status"], "estimated")
        self.assertEqual([i["title"] for i in self.list({"state": "done"})["items"]], ["Autre"])
        with self.assertRaises(ToolError):
            self.list({"state": "nope"})
        found = toolkit.KINDS["preparation"].search
        from paddock.core import db
        from paddock.core.toolkit import ToolContext
        with db.transaction(self.db_path, write=False) as conn:
            hits = found(ToolContext(conn, self.account_id), "test", 10)
        self.assertEqual([h["id"] for h in hits], [ids["prep"]])

    def test_update_with_revision(self) -> None:
        ids = self.build_tree()
        out = self.tool("prep_update", {"node": "preparation", "id": ids["prep"], "base_revision": 1,
                                        "changes": {"state": "in_progress", "target": {"weather": "rainy",
                                                                                      "start_at": None}}})
        self.assertEqual(out["item"]["revision"], 2)
        self.assertEqual(out["item"]["target"]["description"]["weather"], "rainy")
        self.assertIsNone(out["item"]["target"]["description"]["start_at"])
        self.assertEqual(out["item"]["target"]["description"]["surface"], "turf")
        with self.assertRaisesRegex(toolkit.Conflict, "Révision périmée"):
            self.tool("prep_update", {"node": "preparation", "id": ids["prep"], "base_revision": 1,
                                      "changes": {"title": "x"}})
        run = self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": 1,
                                        "changes": {"reasons": "nouvelles", "stat_targets": {"wiz": 500}}})
        self.assertEqual((run["item"]["revision"], run["item"]["reasons"], run["item"]["stat_targets"]),
                         (2, "nouvelles", {"wiz": 500}))
        self.assertEqual(len(run["item"]["keep_rule"]), 5)
        cand = self.tool("prep_update", {"node": "candidate", "id": ids["candidate"], "base_revision": 1,
                                         "changes": {"style": None, "role": "débuffeuse"}})["item"]
        self.assertEqual((cand["style"], cand["role"], len(cand["runs"])), (None, "débuffeuse", 2))
        with self.assertRaisesRegex(ToolError, "base_revision"):
            self.tool("prep_update", {"node": "candidate", "id": ids["candidate"], "changes": {"role": "x"}})

    def test_run_kind_change(self) -> None:
        ids = self.build_tree()
        with self.assertRaisesRegex(ToolError, "card_id"):
            self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": 1,
                                      "changes": {"kind": "parent"}})
        with self.assertRaisesRegex(ToolError, "build"):
            self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": 1,
                                      "changes": {"card_id": 900201}})
        build = self.tool("prep_update", {"node": "run", "id": ids["parent_run"], "base_revision": 1,
                                          "changes": {"kind": "build"}})["item"]
        self.assertEqual(build["card_id"], 900101)

    def test_attach_update_requires_revision_and_detach(self) -> None:
        ids = self.build_tree()
        with self.assertRaisesRegex(ToolError, "déjà rattaché"):
            self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 5003, "label": "discarded"})
        out = self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 5003, "label": "discarded",
                                                "base_revision": 1})
        self.assertEqual((out["item"]["label"], out["item"]["revision"]), ("discarded", 2))
        with self.assertRaisesRegex(toolkit.Conflict, "Révision périmée"):
            self.tool("prep_detach_veteran", {"run_id": ids["run"], "veteran_id": 5003, "base_revision": 1})
        self.tool("prep_detach_veteran", {"run_id": ids["run"], "veteran_id": 5003})
        self.assertEqual(self.get(ids["prep"])["counts"]["veterans"], 1)
        with self.assertRaisesRegex(ToolError, "pas rattaché"):
            self.tool("prep_detach_veteran", {"run_id": ids["run"], "veteran_id": 5003})

    def test_positions_and_order(self) -> None:
        ids = self.build_tree()
        second = self.tool("prep_add", {"node": "candidate", "parent_id": ids["prep"],
                                        "fields": {"card_id": 900201}})["item"]
        self.assertEqual(second["position"], 2)
        self.tool("prep_update", {"node": "candidate", "id": second["id"], "base_revision": 1,
                                  "changes": {"position": 0}})
        self.assertEqual([c["id"] for c in self.get(ids["prep"])["candidates"]], [second["id"], ids["candidate"]])

    def test_cascade(self) -> None:
        ids = self.build_tree()
        self.tool("prep_remove", {"node": "run", "id": ids["parent_run"], "base_revision": 1})
        self.assertEqual(self.count("prep_runs"), 1)
        with self.assertRaisesRegex(toolkit.Conflict, "Révision périmée"):
            self.tool("prep_remove", {"node": "preparation", "id": ids["prep"], "base_revision": 7})
        out = self.tool("prep_remove", {"node": "preparation", "id": ids["prep"], "base_revision": 1})
        self.assertEqual(out["removed"], {"node": "preparation", "id": ids["prep"]})
        self.assertIsNone(out["preparation_updated_at"])
        for table in ("prep_preparations", "prep_candidates", "prep_runs", "prep_run_veterans"):
            self.assertEqual(self.count(table), 0, table)
        self.assertEqual(self.count("roster_veterans"), 4)
        with self.assertRaisesRegex(toolkit.NotFound, "introuvable"):
            self.get(ids["prep"])

    def test_child_change_touches_preparation(self) -> None:
        ids = self.build_tree()
        out = self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": 1,
                                        "changes": {"label": "x"}})
        self.assertEqual(out["preparation_id"], ids["prep"])
        self.assertEqual(out["preparation_updated_at"], self.get(ids["prep"])["updated_at"])
        self.assertEqual(self.get(ids["prep"])["revision"], 1)


class IsolationTest(PrepTestCase):
    def test_other_account_cannot_read_or_write(self) -> None:
        ids = self.build_tree()
        other = self.other_id
        self.assertEqual(self.list(account_id=other)["total"], 0)
        with self.assertRaisesRegex(toolkit.NotFound, "introuvable"):
            self.get(ids["prep"], account_id=other)
        attempts = [
            ("prep_update", {"node": "preparation", "id": ids["prep"], "base_revision": 1,
                             "changes": {"title": "x"}}),
            ("prep_update", {"node": "run", "id": ids["run"], "base_revision": 1, "changes": {"label": "x"}}),
            ("prep_add", {"node": "candidate", "parent_id": ids["prep"], "fields": {"card_id": 900101}}),
            ("prep_add", {"node": "run", "parent_id": ids["candidate"], "fields": {"kind": "build"}}),
            ("prep_remove", {"node": "candidate", "id": ids["candidate"], "base_revision": 1}),
            ("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 6001}),
            ("prep_detach_veteran", {"run_id": ids["run"], "veteran_id": 5001}),
            ("run_compare", {"run_id": ids["run"]}),
        ]
        for name, args in attempts:
            with self.assertRaisesRegex(toolkit.NotFound, "introuvable", msg=name):
                self.tool(name, args, account_id=other)
        self.assertEqual(self.get(ids["prep"])["counts"], {"candidates": 1, "runs": 2, "veterans": 2})

    def test_cannot_use_veteran_of_another_account(self) -> None:
        ids = self.build_tree()
        with self.assertRaisesRegex(toolkit.NotFound, "Vétéran 6001 introuvable"):
            self.tool("prep_attach_veteran", {"run_id": ids["run"], "veteran_id": 6001})
        with self.assertRaisesRegex(toolkit.NotFound, "Vétéran 6001 introuvable"):
            self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": 1,
                                      "changes": {"parents": {"owned": {"veteran_id": 6001}}}})

    def test_owned_deck_checks_own_roster(self) -> None:
        ids = self.build_tree()
        self.import_roster({"support_card_data.json": b"[]"}, self.other_id)
        # La carte 30902 n'est possédée que par le compte principal.
        prep_id = self.tool("prep_create", {"title": "B"}, account_id=self.other_id)["preparation"]["id"]
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep_id, "fields": {"card_id": 900101}},
                         account_id=self.other_id)["item"]
        with self.assertRaisesRegex(ToolError, "non possédée"):
            self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
                "kind": "build", "deck": [{"support_card_id": 30902, "source": "owned"}]}}, account_id=self.other_id)
        self.assertTrue(ids)


class ValidationTest(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ids = self.build_tree()

    def add_run(self, fields: dict) -> dict:
        return self.tool("prep_add", {"node": "run", "parent_id": self.ids["candidate"],
                                      "fields": {"kind": "build", **fields}})

    def test_unknown_game_objects_are_refused(self) -> None:
        cases = [
            ({"scenario_id": 99}, "Scénario 99 inconnu"),
            ({"deck": [{"support_card_id": 31111, "source": "borrowed"}]}, "Carte support 31111 inconnue"),
            ({"keep_rule": [{"type": "skills_all", "skill_ids": [123]}]}, "Skill 123 inconnu"),
            ({"purchases": [{"category": "a", "label": "A", "rank": 1, "skills": [{"skill_id": 5}]}]},
             "Skill 5 inconnu"),
            ({"keep_rule": [{"type": "factor_min", "factor_group_id": 777, "min_stars": 1}]},
             "Groupe de facteurs 777 inconnu"),
        ]
        for fields, message in cases:
            with self.assertRaisesRegex(ToolError, message, msg=str(fields)):
                self.add_run(fields)
        with self.assertRaisesRegex(ToolError, "Carte d'uma 111 inconnue"):
            self.tool("prep_add", {"node": "candidate", "parent_id": self.ids["prep"], "fields": {"card_id": 111}})
        with self.assertRaisesRegex(ToolError, "CM 99 inconnu"):
            self.tool("prep_create", {"title": "x", "cm_id": 99})

    def test_malformed_inputs(self) -> None:
        cases = [
            ({"deck": [{"support_card_id": 30901, "source": "borrowed"}] * 2}, "deux fois"),
            ({"deck": [{"support_card_id": 30902, "source": "borrowed"}] * 7}, "6 cartes"),
            ({"deck": [{"support_card_id": 30901, "source": "lent"}]}, "source"),
            ({"stat_targets": {"speed": 5000}}, "0 à 3000"),
            ({"stat_targets": {"charm": 5}}, "stat inconnue"),
            ({"keep_rule": [{"type": "magic"}]}, "type"),
            ({"keep_rule": [{"type": "aptitude_min", "aptitude": "medium", "min": "Z"}]}, "lettre"),
            ({"keep_rule": [{"type": "skills_count", "skill_ids": [290001], "min": 2}]}, "min"),
            ({"parents": {"borrowed": {"lender_id": "abc"}}}, "chiffres"),
            ({"reasons": "a\x00b"}, "caractères de contrôle"),
            ({"label": "x" * 201}, "200"),
            ({"bogus": 1}, "bogus"),
            # Messages qui disent la forme attendue (essai de bout en bout : le modèle devinait).
            ({"keep_rule": [{"type": "skills_all", "skills": [290001]}]}, "attendus : skill_ids, label"),
            ({"purchases": [{"category": "a", "skills": [290001]}]}, r"objet \{skill_id, note\} attendu"),
        ]
        for fields, message in cases:
            with self.assertRaisesRegex(ToolError, message, msg=str(fields)[:80]):
                self.add_run(fields)
        with self.assertRaisesRegex(ToolError, "titre"):
            self.tool("prep_create", {"title": "  "})
        with self.assertRaisesRegex(ToolError, "distance"):
            self.tool("prep_create", {"title": "t", "target": {"distance": "loin"}})
        with self.assertRaisesRegex(ToolError, "date_status"):
            self.tool("prep_create", {"title": "t", "target": {"date_status": "rumeur"}})
        with self.assertRaisesRegex(ToolError, "node"):
            self.tool("prep_update", {"node": "veteran", "id": 1, "base_revision": 1, "changes": {}})

    def test_aliases_and_text(self) -> None:
        run = self.add_run({"keep_rule": [{"type": "aptitude_min", "aptitude": "middle", "min": "a"}],
                            "reasons": "ligne 1\nligne 2\t<b>brut</b>"})["item"]
        self.assertEqual(run["keep_rule"][0]["aptitude"], "medium")
        self.assertEqual(run["keep_rule"][0]["min"], "A")
        self.assertEqual(run["reasons"], "ligne 1\nligne 2\t<b>brut</b>")


class WithoutReferenceTest(PrepTestCase):
    with_reference = False

    def test_ids_are_accepted_without_reference(self) -> None:
        prep_id = self.tool("prep_create", {"title": "t", "cm_id": 99})["preparation"]["id"]
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep_id, "fields": {"card_id": 111}})["item"]
        self.assertIsNone(cand["uma"])
        run = self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
            "kind": "build", "scenario_id": 42, "keep_rule": [{"type": "skills_all", "skill_ids": [123]}]}})["item"]
        self.assertEqual(run["keep_rule"][0]["skills"], [
            {"skill_id": 123, "name": None, "need_skill_point": None, "conditions": None, "flags": None}])
        got = self.get(prep_id)
        self.assertEqual(got["target"]["cm"], {"id": 99, "found": False})
        with self.assertRaisesRegex(toolkit.NotFound, "Vétéran 9999 introuvable"):
            self.tool("prep_attach_veteran", {"run_id": run["id"], "veteran_id": 9999})
