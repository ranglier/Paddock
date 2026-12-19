"""Lien scénario > cartes Pal ou Group, et cartes interdites par scénario (référentiel, migration 019).

Règle (relevée sur les données de master.mdb, docs/fr/referentiel.md) : un personnage du scénario
(single_mode_special_chara) qui n'a aucune carte d'uma (card_data) est relié aux cartes support de ce personnage
(support_card_data.chara_id) et aux cartes de groupe dont il est membre (support_card_group) ; une carte interdite
dans ce scénario (single_mode_restrict_support) n'est pas reliée.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from paddock.ref import queries
from paddock.ref.importer import import_master
from tests.support import DbTestCase
from tests.test_ref_fixtures import T0, master_data, write_master

REAL_MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB")


def _support(card_id: int, chara_id: int, card_type: int, rarity: int = 3, command_id: int = 0) -> dict:
    return {"id": card_id, "chara_id": chara_id, "rarity": rarity, "effect_table_id": card_id,
            "unique_effect_id": 0, "command_type": 1 if command_id else 0, "command_id": command_id,
            "support_card_type": card_type, "skill_set_id": 0, "start_date": T0}


def scenario_master() -> dict:
    """Mini master.mdb : scénario 1 avec un personnage non uma (9901, carte Pal 10901 et membre du groupe 30903)
    et un personnage qui a une carte d'uma (9002 : sa carte 30901 n'est pas reliée) ; scénario 2 sans carte."""
    data = master_data()
    data["support_card_data"] += [_support(10901, 9901, 2, rarity=1), _support(30903, 9902, 3),
                                  _support(30906, 9901, 2)]
    data["single_mode_scenario"].append({**data["single_mode_scenario"][0], "id": 2, "sort_id": 2})
    data["single_mode_special_chara"] = [{"id": 11, "scenario_id": 1, "chara_id": 9901},
                                         {"id": 12, "scenario_id": 1, "chara_id": 9002},
                                         {"id": 21, "scenario_id": 2, "chara_id": 9002}]
    data["support_card_group"] = [{"id": 1, "support_card_id": 30903, "chara_id": 9901, "outing_max": 1},
                                  {"id": 2, "support_card_id": 30903, "chara_id": 9903, "outing_max": 1}]
    data["single_mode_restrict_support"] = [{"id": 1, "scenario_id": 1, "support_card_id": 30906},
                                            {"id": 2, "scenario_id": 2, "support_card_id": 30902}]
    return data


class ScenarioCardsImportTest(DbTestCase):
    def rows(self, sql: str) -> list[tuple]:
        return [tuple(r) for r in self.conn().execute(sql)]

    def test_rule_links_non_uma_characters_to_their_cards_and_groups(self) -> None:
        summary = import_master(self.db_path, write_master(self.data_dir / "m.mdb", scenario_master()))
        self.assertEqual(summary["warnings"], [])
        links = self.rows("SELECT scenario_id, support_card_id, chara_id, via FROM ref_scenario_cards "
                          "WHERE retired_at IS NULL ORDER BY scenario_id, support_card_id")
        # 30901 (personnage 9002, qui a une carte d'uma) n'est pas reliée ; 30906 est interdite en scénario 1.
        self.assertEqual(links, [(1, 10901, 9901, "card"), (1, 30903, 9901, "group")])
        restricted = self.rows("SELECT scenario_id, support_card_id FROM ref_scenario_restricted_cards "
                               "WHERE retired_at IS NULL ORDER BY scenario_id")
        self.assertEqual(restricted, [(1, 30906), (2, 30902)])

    def test_queries_give_the_cards_of_a_scenario(self) -> None:
        import_master(self.db_path, write_master(self.data_dir / "m.mdb", scenario_master()))
        conn = self.conn()
        self.assertEqual([c["support_card_id"] for c in queries.scenario_cards(conn, 1)], [10901, 30903])
        self.assertEqual(queries.scenario_cards(conn, 2), [])
        self.assertEqual(queries.scenario_restricted_cards(conn, 2), [30902])
        scenario = queries.scenario(conn, 1)
        self.assertEqual([c["support_card_id"] for c in scenario["cards"]], [10901, 30903])
        self.assertIn("relevé sur les données", scenario["cards_rule"])

    def test_missing_tables_are_tolerated(self) -> None:
        data = scenario_master()
        import_master(self.db_path, write_master(self.data_dir / "m.mdb", data))
        del data["single_mode_special_chara"], data["single_mode_restrict_support"], data["support_card_group"]
        summary = import_master(self.db_path, write_master(self.data_dir / "m.mdb", data))
        self.assertTrue(any("single_mode_special_chara" in w for w in summary["warnings"]))
        self.assertNotIn("ref_scenario_cards", summary["tables"])
        # Rien n'est retiré quand la table source manque.
        self.assertEqual(self.rows("SELECT COUNT(*) FROM ref_scenario_cards WHERE retired_at IS NULL"), [(2,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM ref_scenario_restricted_cards WHERE retired_at IS NULL"),
                         [(2,)])

    def test_missing_group_table_keeps_direct_links(self) -> None:
        data = scenario_master()
        del data["support_card_group"]
        summary = import_master(self.db_path, write_master(self.data_dir / "m.mdb", data))
        self.assertTrue(any("support_card_group" in w for w in summary["warnings"]))
        self.assertEqual(self.rows("SELECT support_card_id FROM ref_scenario_cards WHERE retired_at IS NULL"),
                         [(10901,)])


@unittest.skipUnless(REAL_MASTER, "PADDOCK_TEST_MASTER_MDB non défini")
class RealMasterScenarioCardsTest(DbTestCase):
    def test_four_known_scenario_cards(self) -> None:
        import_master(self.db_path, Path(REAL_MASTER))
        conn = self.conn()
        cards = {s: {c["support_card_id"] for c in queries.scenario_cards(conn, s)} for s in range(1, 6)}
        # URA : Aoi Kiryuin ; Unity Cup : Riko Kashimoto ; Grand Concert : Light Hello ; Grandmasters : Progenitors
        # and Guides (carte de groupe) ; TS Climax (4) : aucune carte.
        self.assertIn(20021, cards[1])
        self.assertIn(30036, cards[2])
        self.assertIn(30052, cards[3])
        self.assertEqual(cards[4], set())
        self.assertIn(30137, cards[5])
        types = {r[0] for r in conn.execute(
            "SELECT DISTINCT s.support_card_type FROM ref_scenario_cards l JOIN ref_support_cards s "
            "ON s.id = l.support_card_id WHERE l.retired_at IS NULL")}
        self.assertEqual(types, {2, 3})
        self.assertEqual(queries.scenario_restricted_cards(conn, 2), [30081])


if __name__ == "__main__":
    unittest.main()
