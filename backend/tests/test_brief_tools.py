"""cm_brief : dossier d'une cible sur référentiel et roster factices, référentiel vide, rubriques, pagination."""

from __future__ import annotations

import json

from unittest import mock

from paddock.brief import brief
from paddock.brief import tools as brief_tools  # noqa: F401  (déclare cm_brief)
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolError
from paddock.knowledge import model as knowledge
from tests.test_prep_support import PrepTestCase

FREE = {"target": {"surface": "turf", "distance": 2000}, "style": "Pace Chaser"}


class BriefTestCase(PrepTestCase):
    def brief(self, args: dict, account_id: int | None = None) -> dict:
        return self.tool("cm_brief", args, account_id)

    def add_note(self, links: list, level: str = "fact", account_id: int | None = -1, title: str = "") -> int:
        owner = self.account_id if account_id == -1 else account_id
        with db.transaction(self.db_path) as conn:
            return knowledge.create_note(conn, level=level, account_id=owner, body=f"texte {title}",
                                         title=title, source_label="test", status="heuristic", author="player",
                                         links=links)


class CmBriefTest(BriefTestCase):
    def test_registry(self) -> None:
        self.assertFalse(toolkit.TOOLS["cm_brief"].write)

    def test_cm_target(self) -> None:
        out = self.brief({"cm_id": 22, "style": "pace"})
        target = out["target"]
        self.assertEqual((target["source"], target["surface"], target["distance"], target["distance_category"]),
                         ("cm", "dirt", 1600, "mile"))
        self.assertEqual(target["cm"]["date_status"], "confirmed")
        self.assertEqual(target["course"]["track_name"], "Test Racecourse")
        self.assertEqual(target["codes"], {"ground_type": 2, "distance_type": 2, "running_style": 2})
        self.assertEqual(len(target["races"]), 2)
        self.assertEqual(out["missing"], [])
        supports = out["supports"]["items"]
        self.assertEqual([s["support_card_id"] for s in supports], [30901, 30902])
        self.assertEqual((supports[0]["level"], supports[0]["limit_break_count"]), (50, 4))
        hints = supports[0]["hints"]
        self.assertEqual((hints["total"], hints["compatible"]), (5, 4))
        self.assertEqual([h["skill_id"] for h in hints["incompatible"]], [290002])
        self.assertEqual(hints["incompatible"][0]["conflicts"], ["distance_type==3"])
        # Aucun vétéran n'a d'aptitude A sur dirt.
        self.assertEqual(out["veterans"]["total"], 0)
        self.assertTrue(out["veterans"]["filter"]["applied"])

    def test_free_target_umas_and_veterans(self) -> None:
        out = self.brief(FREE)
        target = out["target"]
        self.assertEqual((target["source"], target["distance_category"], target["style"], target["cm"]),
                         ("free", "medium", "pace", None))
        self.assertEqual(target["distance_category_source"].split(" ")[0], "déduite")
        umas = out["umas"]
        self.assertEqual(([u["card_id"] for u in umas["items"]], umas["total"]), ([900101, 900201], 2))
        alpha = umas["items"][0]
        self.assertEqual(alpha["aptitudes"], {"surface": {"turf": "A"}, "distance": {"medium": "A"},
                                              "styles": {"front": "G", "pace": "A", "late": "A", "end": "C"}})
        self.assertEqual((alpha["rarity"], alpha["talent_level"]), (3, 2))
        unique = alpha["unique_skill"]
        self.assertIn("activate_count_heal", unique["conditions"][0]["condition"])
        self.assertIn("activate_count_heal", unique["flags"]["variables"])
        self.assertNotIn("rule", unique["flags"])
        self.assertEqual([s["skill_id"] for s in alpha["skills"]], [290001, 290002])
        hints = out["supports"]["items"][0]["hints"]
        self.assertEqual((hints["total"], hints["compatible"]), (5, 3))
        self.assertEqual([h["skill_id"] for h in hints["incompatible"]], [290003, 290005])
        veterans = out["veterans"]
        self.assertEqual(([v["id"] for v in veterans["items"]], veterans["total"]), ([5001], 1))
        vet = veterans["items"][0]
        self.assertEqual(vet["aptitudes"], {"turf": "A", "medium": "A", "pace": "A"})
        self.assertEqual(vet["sparks"]["blue"], [{"factor_id": 103, "name": "Speed", "stars": 3}])
        self.assertEqual(vet["sparks"]["pink"], [{"factor_id": 3301, "name": "Medium", "stars": 1}])
        self.assertEqual([a["position_id"] for a in vet["lineage"]], [10, 11, 12, 20, 21, 22])
        self.assertEqual(vet["lineage"][0]["sparks"]["blue"], [{"factor_id": 101, "name": "Speed", "stars": 1}])
        self.assertIsNotNone(out["freshness"]["reference"]["imported_at"])
        self.assertIsNotNone(out["freshness"]["veterans"]["last_import_at"])

    def test_veterans_without_style_and_left_ones(self) -> None:
        out = self.brief({"target": {"surface": "turf", "distance": 2000}})
        self.assertEqual([v["id"] for v in out["veterans"]["items"]], [5001, 5002, 5003])
        self.assertEqual(set(out["veterans"]["items"][0]["aptitudes"]),
                         {"turf", "medium", "front", "pace", "late", "end"})
        out = self.brief({"target": {"surface": "turf", "distance": 2000}, "min_aptitude": "S"})
        self.assertEqual([v["id"] for v in out["veterans"]["items"]], [])
        self.import_roster({"trained_chara_data.json": json.dumps([]).encode()})
        self.assertEqual(self.brief(FREE)["veterans"]["total"], 0)

    def test_explicit_distance_category(self) -> None:
        out = self.brief({"target": {"surface": "turf", "distance": 1800, "distance_category": "middle"}})
        self.assertEqual((out["target"]["distance_category"], out["target"]["distance_category_source"]),
                         ("medium", "fournie"))

    def test_knowledge(self) -> None:
        cm_note = self.add_note([("cm", "22")], account_id=None, title="cm")
        track_note = self.add_note([("track", "10006")], title="piste")
        uma_note = self.add_note([("uma", "900101")], title="uma")
        general = self.add_note([("general", "méthode")], title="générale")
        rule = self.add_note([], level="rule", title="règle")
        self.add_note([("skill", "290001")], title="hors sujet")
        self.add_note([("cm", "22")], account_id=self.other_id, title="autre compte")
        ids = [n["id"] for n in self.brief({"cm_id": 22})["knowledge"]["items"]]
        self.assertEqual(sorted(ids), sorted([cm_note, track_note, uma_note, general, rule]))
        free = self.brief(FREE)["knowledge"]
        self.assertEqual(sorted(n["id"] for n in free["items"]), sorted([uma_note, general, rule]))
        item = free["items"][0]
        for key in ("age_days", "state", "status", "due", "due_reasons", "links", "source"):
            self.assertIn(key, item)
        other = self.brief({"cm_id": 22}, account_id=self.other_id)["knowledge"]["items"]
        self.assertNotIn(uma_note, [n["id"] for n in other])

    def test_sections_and_pagination(self) -> None:
        out = self.brief({**FREE, "sections": ["supports"], "page": {"supports": {"offset": 0, "limit": 1}}})
        self.assertEqual(set(out), {"request", "supports", "freshness", "missing", "notice"})
        supports = out["supports"]
        self.assertEqual(([s["support_card_id"] for s in supports["items"]], supports["total"],
                          supports["next_offset"]), ([30901], 2, 1))
        page2 = self.brief({**FREE, "sections": ["supports"], "page": {"supports": {"offset": 1, "limit": 1}}})
        self.assertEqual(([s["support_card_id"] for s in page2["supports"]["items"]],
                          page2["supports"]["next_offset"]), ([30902], None))
        capped = self.brief({**FREE, "sections": ["supports", "umas"],
                             "page": {"supports": {"limit": 500}, "umas": {"limit": 500}}})
        self.assertEqual((capped["supports"]["limit"], capped["umas"]["limit"]),
                         (brief.PAGES["supports"][1], brief.PAGES["umas"][1]))
        with self.assertRaisesRegex(ToolError, "sections"):
            self.brief({**FREE, "sections": ["everything"]})

    def test_size_budget_trims_pages(self) -> None:
        """Intégration C2 : au-delà du budget, les rubriques les plus lourdes sont raccourcies, next_offset reprend
        au premier élément retiré et size_trimmed le signale ; la réponse reste sous le budget."""
        full = self.brief({**FREE, "page": {"supports": {"limit": 60}, "umas": {"limit": 30}}})
        size = len(json.dumps(full, ensure_ascii=False).encode())
        budget = size - 300
        with mock.patch.object(brief, "BUDGET_BYTES", budget):
            out = self.brief({**FREE, "page": {"supports": {"limit": 60}, "umas": {"limit": 30}}})
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False).encode()), budget)
        trimmed = [k for k in brief.PAGES if out.get(k, {}).get("size_trimmed")]
        self.assertTrue(trimmed)
        for key in trimmed:
            part = out[key]
            self.assertEqual(part["limit"], len(part["items"]))
            self.assertEqual(part["next_offset"], part["offset"] + len(part["items"]))
        self.assertIn("size_trimmed", out["notice"])

    def test_default_pages_are_small(self) -> None:
        self.assertEqual({k: v[0] for k, v in brief.PAGES.items()},
                         {"umas": 10, "supports": 20, "veterans": 6, "knowledge": 10, "affinities": 10,
                          "unique_chains": 10})
        from paddock.core import mcp
        self.assertLessEqual(brief.BUDGET_BYTES, mcp.RESULT_MAX * 3 // 4)

    def test_input_errors(self) -> None:
        for args, message in (({}, "cm_id ou target"), ({"cm_id": 22, **FREE}, "cm_id ou target"),
                              ({"target": {"surface": "turf"}}, "distance"),
                              ({"target": {"surface": "sand", "distance": 2000}}, "surface"),
                              ({**FREE, "style": "fast"}, "style"), ({**FREE, "min_aptitude": "Z"}, "lettre"),
                              ({"cm_id": 999}, "CM 999 inconnu")):
            with self.assertRaisesRegex(ToolError, message, msg=str(args)):
                self.brief(args)

    def test_facts_only(self) -> None:
        text = json.dumps(self.brief({"cm_id": 22, "style": "pace"}))
        for word in ('"score"', "ranking", "best", "recommend"):
            self.assertNotIn(word, text)

    def test_empty_roster_is_reported(self) -> None:
        out = self.brief(FREE, account_id=self.add_account("vide"))
        codes = [m["code"] for m in out["missing"]]
        self.assertEqual(codes, ["roster_umas_empty", "roster_supports_empty", "roster_veterans_empty"])
        self.assertEqual(out["umas"]["total"], 0)


class EmptyReferenceTest(BriefTestCase):
    with_reference = False

    def test_free_target_without_reference(self) -> None:
        out = self.brief(FREE)
        self.assertEqual([m["code"] for m in out["missing"]], ["reference_empty"])
        uma = out["umas"]["items"][0]
        self.assertEqual((uma["card_id"], uma["in_reference"], uma["name"], uma["unique_skill"], uma["aptitudes"]),
                         (900101, False, None, None, None))
        support = out["supports"]["items"][0]
        self.assertEqual((support["name"], support["hints"]), (None, None))
        veterans = out["veterans"]
        self.assertTrue(veterans["filter"]["applied"])
        self.assertEqual([v["id"] for v in veterans["items"]], [5001])
        self.assertEqual(veterans["items"][0]["sparks"]["unclassified"], [103, 3301])
        self.assertIsNone(out["freshness"]["reference"]["imported_at"])

    def test_cm_without_reference(self) -> None:
        out = self.brief({"cm_id": 22})
        self.assertEqual([m["code"] for m in out["missing"]], ["reference_empty", "cm_unknown", "track_unknown"])
        self.assertEqual(out["target"]["cm"], {"id": 22, "found": False})
        self.assertFalse(out["veterans"]["filter"]["applied"])
        self.assertEqual(out["veterans"]["total"], 3)
