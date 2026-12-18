"""Kinds du référentiel exposés au connecteur : list, get, search, pagination, fraîcheur."""

from __future__ import annotations

from paddock.core import db
from paddock.core.toolkit import KINDS, ToolContext, ToolError
from paddock.ref import tools
from paddock.ref.importer import import_master
from tests.support import DbTestCase
from tests.test_ref_fixtures import write_master


class ToolsTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.master = write_master(self.data_dir / "master.mdb")
        self.summary = import_master(self.db_path, self.master)
        self.conn_ = db.connect(self.db_path)
        self.addCleanup(self.conn_.close)
        self.ctx = ToolContext(conn=self.conn_, account_id=self.account_id)

    def kind(self, name: str):
        return KINDS[name]

    def test_kinds_are_registered_with_ref_scope(self) -> None:
        for name in ("skill", "uma", "character", "support_card", "factor", "race", "cm", "scenario"):
            self.assertEqual(KINDS[name].scope, "ref")
            self.assertIs(KINDS[name], tools.REF_KINDS[name])

    def test_every_answer_carries_freshness(self) -> None:
        listed = self.kind("skill").list(self.ctx, {}, 0, 5)
        self.assertEqual(listed["freshness"]["sha256"], self.summary["sha256"])
        got = self.kind("skill").get(self.ctx, 290001)
        self.assertEqual(got["freshness"]["imported_at"], self.summary["imported_at"])
        found = self.kind("skill").search(self.ctx, "push", 5)
        self.assertEqual(found[0]["freshness"]["sha256"], self.summary["sha256"])

    def test_skill_list_filters_and_pagination(self) -> None:
        kind = self.kind("skill")
        everything = kind.list(self.ctx, {}, 0, 100)
        self.assertEqual(everything["total"], 9)
        page = kind.list(self.ctx, {}, 2, 3)
        self.assertEqual([i["id"] for i in page["items"]], [i["id"] for i in everything["items"][2:5]])
        self.assertEqual((page["offset"], page["limit"], page["total"]), (2, 3, 9))
        medium = kind.list(self.ctx, {"distance": "medium"}, 0, 25)
        self.assertEqual([i["id"] for i in medium["items"]], [290002, 290004])
        pace = kind.list(self.ctx, {"style": 2}, 0, 25)
        self.assertEqual([i["id"] for i in pace["items"]], [290001, 290007])
        dirt = kind.list(self.ctx, {"surface": "dirt", "name": "dash"}, 0, 25)
        self.assertEqual([i["id"] for i in dirt["items"]], [290005])
        self.assertEqual(kind.list(self.ctx, {"rarity": 5}, 0, 25)["total"], 1)
        self.assertEqual(kind.list(self.ctx, {"effect_type": 21}, 0, 25)["items"][0]["id"], 290002)
        with self.assertRaises(ToolError):
            kind.list(self.ctx, {"colour": "red"}, 0, 25)
        with self.assertRaises(ToolError):
            kind.list(self.ctx, {"style": "flying"}, 0, 25)

    def test_skill_condition_filter(self) -> None:
        # Essai de bout en bout : retrouver l'unique « trois récupérations » sans filtre de condition demandait de
        # parcourir toutes les umas possédées.
        kind = self.kind("skill")
        found = kind.list(self.ctx, {"condition": "activate_count_heal>=3"}, 0, 25)
        self.assertEqual([i["id"] for i in found["items"]], [190011, 990011])
        both = kind.list(self.ctx, {"condition": "running_style==2&phase_firsthalf_random==2"}, 0, 25)
        self.assertEqual([i["id"] for i in both["items"]], [290001])
        second_block = kind.list(self.ctx, {"condition": "order==1"}, 0, 25)
        self.assertEqual([i["id"] for i in second_block["items"]], [290007])
        self.assertEqual(kind.list(self.ctx, {"condition": "100%_"}, 0, 25)["total"], 0)

    def test_cm_course_filters(self) -> None:
        cm = self.kind("cm")
        self.assertEqual(cm.list(self.ctx, {"surface": "dirt", "distance": 1600}, 0, 25)["total"], 1)
        self.assertEqual(cm.list(self.ctx, {"surface": "turf"}, 0, 25)["total"], 0)
        self.assertEqual(cm.list(self.ctx, {"track": "test race"}, 0, 25)["total"], 1)
        self.assertEqual(cm.list(self.ctx, {"track": "autre"}, 0, 25)["total"], 0)

    def test_skill_get_by_id_or_name_with_reverse_lookups(self) -> None:
        kind = self.kind("skill")
        skill = kind.get(self.ctx, "Pressure Wave")
        self.assertEqual(skill["id"], 290002)
        self.assertEqual([u["id"] for u in skill["own_skill_of"]], [900101, 900201])
        self.assertEqual([c["id"] for c in skill["hint_from"]], [30901])
        unique = kind.get(self.ctx, "190011")
        self.assertEqual([u["id"] for u in unique["unique_of"]], [900101, 900201])
        ambiguous = kind.get(self.ctx, "Fake Miracle")
        self.assertEqual([m["id"] for m in ambiguous["matches"]], [190011, 990011])
        with self.assertRaises(ToolError):
            kind.get(self.ctx, 1)

    def test_uma_and_character(self) -> None:
        uma = self.kind("uma")
        self.assertEqual([i["id"] for i in uma.list(self.ctx, {"skill_id": 290006}, 0, 25)["items"]], [900201])
        self.assertEqual(uma.list(self.ctx, {"name": "dawn"}, 0, 25)["total"], 1)
        got = uma.get(self.ctx, 900101)
        self.assertEqual(got["unique_skill"]["name"], "Fake Miracle")
        chara = self.kind("character")
        self.assertEqual(chara.list(self.ctx, {"name": "beta"}, 0, 25)["items"][0]["id"], 9002)
        self.assertEqual(chara.get(self.ctx, 9002)["support_cards"][0]["id"], 30901)

    def test_support_card_list_with_hint_share(self) -> None:
        kind = self.kind("support_card")
        speed = kind.list(self.ctx, {"type": "speed"}, 0, 25)
        self.assertEqual([i["id"] for i in speed["items"]], [30901])
        share = kind.list(self.ctx, {"style": "pace", "distance": "medium", "id": 30901}, 0, 25)
        self.assertEqual((share["items"][0]["hints_total"], share["items"][0]["hints_compatible"]), (5, 4))
        self.assertEqual([i["id"] for i in kind.list(self.ctx, {"hint_skill_id": 290001}, 0, 25)["items"]],
                         [30901, 30902])
        card = kind.get(self.ctx, 30901)
        self.assertEqual(len(card["hints"]), 5)

    def test_factor_race_cm_scenario(self) -> None:
        self.assertEqual([i["id"] for i in self.kind("factor").list(self.ctx, {"stars": 3}, 0, 25)["items"]], [103])
        self.assertEqual(self.kind("factor").get(self.ctx, 101)["stars"], 1)
        race = self.kind("race")
        self.assertEqual(race.list(self.ctx, {"surface": "dirt", "distance_min": 1500}, 0, 25)["total"], 1)
        self.assertEqual(race.list(self.ctx, {"surface": "turf"}, 0, 25)["total"], 0)
        self.assertEqual(race.get(self.ctx, 6026)["track_name"], "Test Racecourse")
        cm = self.kind("cm")
        listed = cm.list(self.ctx, {}, 0, 25)["items"][0]
        self.assertEqual((listed["name"], listed["distance"], listed["surface"]), ("Test Cup", 1600, "dirt"))
        self.assertEqual(cm.get(self.ctx, 22)["course"]["track_name"], "Test Racecourse")
        self.assertEqual(self.kind("scenario").search(self.ctx, "scenario", 5)[0]["id"], 1)

    def test_search_is_bounded(self) -> None:
        found = self.kind("skill").search(self.ctx, "e", 2)
        self.assertEqual(len(found), 2)
        self.assertEqual(found[0]["kind"], "skill")

    def test_search_carries_badge_fields(self) -> None:
        # L'interface affiche les badges (rareté, type de carte) dans la recherche globale sans relire chaque fiche.
        skill = self.kind("skill").search(self.ctx, "pressure", 5)[0]
        self.assertEqual((skill["id"], skill["rarity"]), (290002, 2))
        card = self.kind("support_card").search(self.ctx, "gamma", 5)[0]
        self.assertEqual((card["rarity"], card["type_label"], card["support_card_type"]), (3, "Stamina", 1))
        uma = self.kind("uma").search(self.ctx, "iron test", 5)[0]
        self.assertEqual(uma["default_rarity"], 1)
        self.assertNotIn("rarity", self.kind("scenario").search(self.ctx, "scenario", 5)[0])

    def test_freshness_without_import(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM ref_imports")
        listed = self.kind("factor").list(self.ctx, {}, 0, 5)
        self.assertIsNone(listed["freshness"]["imported_at"])
