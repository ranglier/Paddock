"""Critère du jalon J2 sur le vrai master.mdb, désigné par PADDOCK_TEST_MASTER_MDB (ignoré sinon).

Les noms cités sont ceux du critère de validation du cadrage ; aucune donnée du fichier n'est copiée ici.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from paddock.core import db
from paddock.core.toolkit import KINDS, ToolContext
from paddock.ref import tools  # noqa: F401  (déclare les kinds)
from paddock.ref.importer import import_master
from tests.support import DbTestCase

MASTER = os.environ.get("PADDOCK_TEST_MASTER_MDB", "")

# Relevé manuel du projet (cadrage-decisions, indices du deck, part compatible Pace Chaser / Medium) :
# (nom contient, titre contient, indices, compatibles). Mejiro Ramonu : le relevé manuel donnait 5 ; la règle
# mécanique en trouve 6, car Graceful Gait a la condition « distance_type==2&… @ distance_type==3&… » (Mile ou
# Medium), compatible Medium. Écart du relevé manuel, documenté dans docs/fr/referentiel.md.
HINT_SURVEY = [
    ("Agnes Tachyon", "Q≠0", 8, 8),
    ("Narita Brian", "Two Pieces", 8, 5),
    ("Katsuragi Ace", "Hold Aloft the Blazing Torch", 9, 5),
    ("Mejiro Ramonu", "Radiant", 9, 6),
    ("Mejiro Ardan", "My Heart Will Go On", 5, 5),
    ("Sakura Chiyono O", "A Good Heart Blossoms to Its Fullest", 7, 5),
]


@unittest.skipUnless(MASTER and Path(MASTER).is_file(), "PADDOCK_TEST_MASTER_MDB non défini")
class RealMasterTest(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.summary = import_master(self.db_path, Path(MASTER))
        conn = db.connect(self.db_path)
        self.addCleanup(conn.close)
        self.ctx = ToolContext(conn=conn, account_id=self.account_id)

    def test_import_has_no_warning_and_is_idempotent(self) -> None:
        self.assertEqual(self.summary["warnings"], [])
        again = import_master(self.db_path, Path(MASTER))
        self.assertFalse(again["changed"])

    def test_festive_miracle_unique_condition(self) -> None:
        found = KINDS["skill"].get(self.ctx, "Festive Miracle")
        unique = [m for m in found["matches"] if m["rarity"] >= 3]
        self.assertEqual(len(unique), 1)
        skill = KINDS["skill"].get(self.ctx, unique[0]["id"])
        condition = skill["conditions"][0]["condition"]
        self.assertIn("activate_count_heal>=3", condition)
        self.assertIn("distance_rate>=50", condition)
        self.assertEqual(len(skill["unique_of"]), 1)

    def test_cards_giving_head_on(self) -> None:
        skill = KINDS["skill"].get(self.ctx, "Head-On")
        names = [c["name"] for c in skill["hint_from"]]
        self.assertTrue(any("Q≠0" in n and "Agnes Tachyon" in n for n in names), names)
        self.assertTrue(any("Sakura Chiyono O" in n for n in names), names)

    def test_umas_with_dominator(self) -> None:
        skill = KINDS["skill"].get(self.ctx, "Dominator")
        owners = skill["own_skill_of"]
        self.assertEqual(len(owners), 5)
        by_name = {o["name"]: o["need_rank"] for o in owners}
        grass = [n for n in by_name if "Stone-Piercing Blue" in n and "Grass Wonder" in n]
        tachyon = [n for n in by_name if "Tach-nology" in n and "Agnes Tachyon" in n]
        self.assertEqual(len(grass), 1)
        self.assertEqual(len(tachyon), 1)
        self.assertEqual((by_name[grass[0]], by_name[tachyon[0]]), (3, 3))

    def test_hint_survey_pace_medium(self) -> None:
        for chara, title, total, compatible in HINT_SURVEY:
            with self.subTest(card=title):
                listed = KINDS["support_card"].list(
                    self.ctx, {"name": title, "style": "pace", "distance": "medium"}, 0, 25)
                items = [i for i in listed["items"] if chara in i["name"]]
                self.assertEqual(len(items), 1, listed["items"])
                self.assertEqual((items[0]["hints_total"], items[0]["hints_compatible"]), (total, compatible))
