"""Critère du jalon J2 sur le vrai master.mdb, désigné par PADDOCK_TEST_MASTER_MDB (ignoré sinon).

Les objets du critère de validation du cadrage sont désignés par leur identifiant numérique ; aucun nom ni texte du
jeu n'est copié ici.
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
# (identifiant de carte support, indices, compatibles). Carte 30134 : le relevé manuel donnait 5 ; la règle
# mécanique en trouve 6, car l'un de ses skills a une condition « Mile ou Medium », compatible Medium. Écart du
# relevé manuel, documenté dans docs/fr/referentiel.md. Identifiants d'objets du jeu (master.mdb de décembre 2026),
# sans nom ni texte du jeu.
HINT_SURVEY = [(30101, 8, 8), (30044, 8, 5), (30135, 9, 5), (30134, 9, 6), (20034, 5, 5), (30109, 7, 5)]
# Skill unique (rareté 5) et sa version héritée ; skill en indice ; skill en propre de cinq cartes d'uma.
UNIQUE_SKILL, INHERITED_SKILL = 110061, 910061
HINTED_SKILL, HINT_CARDS = 201902, (30101, 30109)
OWN_SKILL, OWN_SKILL_CARDS = 201151, {101101: 3, 101701: 3, 103201: 3, 103702: 3, 106002: 3}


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

    def test_unique_skill_condition(self) -> None:
        skill = KINDS["skill"].get(self.ctx, UNIQUE_SKILL)
        self.assertGreaterEqual(skill["rarity"], 3)
        condition = skill["conditions"][0]["condition"]
        self.assertIn("activate_count_heal>=3", condition)
        self.assertIn("distance_rate>=50", condition)
        self.assertEqual(len(skill["unique_of"]), 1)
        # Recherche par nom exact : la version unique et la version héritée portent le même nom.
        found = KINDS["skill"].get(self.ctx, skill["name"])
        self.assertEqual(sorted(m["id"] for m in found["matches"]), [UNIQUE_SKILL, INHERITED_SKILL])

    def test_cards_giving_a_hint(self) -> None:
        skill = KINDS["skill"].get(self.ctx, HINTED_SKILL)
        ids = {c["id"] for c in skill["hint_from"]}
        self.assertTrue(set(HINT_CARDS) <= ids, ids)

    def test_umas_with_own_skill(self) -> None:
        owners = KINDS["skill"].get(self.ctx, OWN_SKILL)["own_skill_of"]
        self.assertEqual({o["id"]: o["need_rank"] for o in owners}, OWN_SKILL_CARDS)

    def test_hint_survey_pace_medium(self) -> None:
        for card_id, total, compatible in HINT_SURVEY:
            with self.subTest(card=card_id):
                listed = KINDS["support_card"].list(
                    self.ctx, {"id": card_id, "style": "pace", "distance": "medium"}, 0, 25)
                self.assertEqual(len(listed["items"]), 1, listed["items"])
                item = listed["items"][0]
                self.assertEqual((item["hints_total"], item["hints_compatible"]), (total, compatible))
