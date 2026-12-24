"""Lectures du référentiel : skills, umas, cartes support et indices, recherches inverses, facteurs, CM."""

from __future__ import annotations

from paddock.ref import conditions, queries
from paddock.ref.importer import import_master
from tests.support import DbTestCase
from tests.test_ref_fixtures import master_data, write_master


class QueriesTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.master = write_master(self.data_dir / "master.mdb")
        import_master(self.db_path, self.master)
        self.db = self.conn()

    def test_last_import(self) -> None:
        info = queries.last_import(self.db)
        self.assertEqual(len(info["sha256"]), 64)
        self.assertTrue(info["imported_at"].endswith("Z"))

    def test_skill_conditions_and_readable_effects(self) -> None:
        skill = queries.skill(self.db, 290002)
        self.assertEqual((skill["name"], skill["rarity"], skill["need_skill_point"]), ("Pressure Wave", 2, 160))
        block = skill["conditions"][0]
        self.assertEqual(block["condition"], "distance_type==3&phase_random==2&order_rate>50")
        self.assertEqual((block["duration_base_s"], block["cooldown_base_s"]), (3.0, 500.0))
        effect = block["effects"][0]
        self.assertEqual((effect["ability_type"], effect["value"], effect["unit"]), (21, -0.25, "m/s"))
        self.assertEqual(effect["target_type"], 9)
        self.assertTrue(effect["label"])
        cls = skill["condition_profile"]
        self.assertEqual(cls["distance_required"], [3])
        self.assertIsNone(cls["style_required"])
        self.assertEqual(cls["depends_on_position"], ["order_rate"])
        self.assertEqual(cls["random_point"], ["phase_random"])
        self.assertEqual(cls["variables"], ["distance_type", "order_rate", "phase_random"])

    def test_skill_without_duration_and_two_blocks(self) -> None:
        green = queries.skill(self.db, 290006)
        self.assertIsNone(green["conditions"][0]["duration_base_s"])
        self.assertEqual(green["conditions"][0]["duration_kind"], "permanent")
        self.assertEqual(green["conditions"][0]["effects"][0]["value"], 40.0)
        double = queries.skill(self.db, 290007)
        self.assertEqual([b["idx"] for b in double["conditions"]], [1, 2])
        self.assertEqual(double["condition_profile"]["style_required"], [1, 2])
        self.assertEqual(double["condition_profile"]["depends_on_other_runner"], ["bashin_diff_behind"])

    def test_profile_says_whether_every_branch_depends(self) -> None:
        def cases(*blocks):
            out = conditions.profile(list(blocks))
            return out["position_in_all_cases"], out["other_runner_in_all_cases"]
        self.assertEqual(cases((None, "order_rate<=50@is_lastspurt==1")), (False, False))
        self.assertEqual(cases((None, "order_rate<=50@order==1&near_count>=1")), (True, False))
        self.assertEqual(cases(("near_count>=1", "order==1@phase==1")), (False, True))   # précondition : tous les cas
        self.assertEqual(cases((None, "order==1"), (None, "phase==1")), (False, False))
        self.assertEqual(cases((None, "phase==1")), (False, False))
        self.assertEqual(cases(), (False, False))
        self.assertEqual(conditions.profile([(None, "distance_diff_top_float<=5")])["depends_on_position"],
                         ["distance_diff_top_float"])

    def test_inherited_unique_points_to_its_source(self) -> None:
        skill = queries.skill(self.db, 990011)
        self.assertEqual(skill["unique_skill_id_1"], 190011)
        self.assertEqual(skill["need_skill_point"], 200)

    def test_unknown_skill_returns_none(self) -> None:
        self.assertIsNone(queries.skill(self.db, 1))

    def test_uma_card_with_own_skills_and_unique(self) -> None:
        card = queries.uma_card(self.db, 900101)
        self.assertEqual(card["title"], "[Dawn Test]")
        self.assertEqual(card["aptitudes"]["distance"]["medium"], {"value": 7, "grade": "A"})
        self.assertEqual([(s["skill_id"], s["need_rank"]) for s in card["skills"]], [(290001, 0), (290002, 3)])
        unique = card["unique_skill"]
        self.assertEqual(unique["id"], 190011)
        self.assertIn("activate_count_heal>=3", unique["conditions"][0]["condition"])
        self.assertEqual(len(card["rarities"]), 3)

    def test_support_card_hints_and_compatible_share(self) -> None:
        card = queries.support_card(self.db, 30901)
        self.assertEqual(card["type_label"], "Speed")
        self.assertEqual(card["effects"][0]["levels"], {"init": 10, "lv25": 15, "lv40": 20})
        self.assertEqual(card["unique_effect"]["unlock_level"], 30)
        hints = queries.support_card_hints(self.db, 30901, style=2, distance=3)
        self.assertEqual((hints["total"], hints["compatible"]), (5, 4))
        by_skill = {h["skill_id"]: h for h in hints["hints"]}
        self.assertFalse(by_skill[290003]["compatible"])
        self.assertEqual(by_skill[290003]["conflicts"], ["distance_type==2"])
        self.assertTrue(by_skill[290004]["compatible"])
        self.assertEqual(hints["other_gains"][0]["gain_type"], 1)
        turf = queries.support_card_hints(self.db, 30901, style=2, distance=3, surface=1)
        self.assertEqual(turf["compatible"], 3)
        unconstrained = queries.support_card_hints(self.db, 30901)
        self.assertEqual(unconstrained["compatible"], 5)

    def test_reverse_searches(self) -> None:
        cards = queries.cards_giving_hint(self.db, 290001)
        self.assertEqual([c["id"] for c in cards], [30901, 30902])
        umas = queries.umas_with_skill(self.db, 290002)
        self.assertEqual([(u["id"], u["need_rank"]) for u in umas], [(900101, 3), (900201, 3)])
        self.assertEqual([u["id"] for u in queries.umas_with_unique(self.db, 190011)], [900101, 900201])
        self.assertEqual(queries.find_skill_ids(self.db, "fake miracle"), [190011, 990011])

    def test_factor_and_cm(self) -> None:
        factor = queries.factor(self.db, 103)
        self.assertEqual((factor["name"], factor["stars"], factor["factor_type"]), ("Speed", 3, 1))
        cm = queries.cm(self.db, 22)
        self.assertEqual(cm["name"], "Test Cup")
        self.assertEqual(len(cm["rounds"]), 2)
        race = cm["races"][0]
        self.assertEqual((race["race_name"], race["distance"], race["track_name"]), ("Test Cup Race", 1600,
                                                                                    "Test Racecourse"))
        self.assertEqual((race["surface"], race["turn_label"], race["season"]), ("dirt", "left", 4))
        self.assertEqual(cm["course"]["distance"], 1600)

    def test_race_and_scenario_and_character(self) -> None:
        race = queries.race(self.db, 6026)
        self.assertEqual((race["distance"], race["surface"], race["track_short_name"]), (1600, "dirt", "Testville"))
        self.assertEqual(race["instances"][0]["id"], 600026)
        self.assertEqual(queries.scenario(self.db, 1)["name"], "Test Scenario")
        chara = queries.character(self.db, 9002)
        self.assertEqual([c["id"] for c in chara["uma_cards"]], [900201])
        self.assertEqual([c["id"] for c in chara["support_cards"]], [30901])
        self.assertEqual(sorted(chara["relation_types"]), [101, 102])

    def test_retired_rows_are_hidden(self) -> None:
        data = master_data()
        data["single_mode_hint_gain"] = [h for h in data["single_mode_hint_gain"] if h["id"] != 7]
        write_master(self.master, data)
        import_master(self.db_path, self.master)
        self.assertEqual([c["id"] for c in queries.cards_giving_hint(self.db, 290001)], [30901])
